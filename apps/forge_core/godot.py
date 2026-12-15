"""Godot Manager: the official Godot editors, side by side. Every version Godot has released (stable ones, and the
previews when asked for) can be downloaded, standard or .NET (C#), each checked against the release's SHA-512 sums
before it's kept; one is the default (what Code and the `godot` command use); their export templates go where Godot
looks for them; and the projects Godot knows about open in the version they were made with.

Where things are:
    ~/.local/share/huginn/godot/<tag>[-dotnet]/      one version: the editor, and huginn-godot.json saying what it is
    ~/.local/share/applications/huginn-godot-*.desktop   each version in the app list
    ~/.local/bin/godot, godot4, godot3, godot-mono   the defaults, as commands (links)
    ~/.local/share/godot/export_templates/<4.3.stable[.mono]>/   export templates, where Godot itself puts them
    ~/.config/huginn/godot.json                       the default, the projects added here, whether previews show
The releases come from github.com/godotengine/godot-builds (Godot's own archive of every build).

    forge_core/godot.py --fetch-newest [--into DIR]   (never as root) the newest stable Godot, unless one is here, and its
                                                  launcher and command; exits 75 while offline. --into: only the
                                                  download, into DIR/huginn/godot (the installer moves it in place)
Game development chosen when installing: the installer fetches it (online), or the first start does."""
import errno
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import sys
import tempfile
import urllib.error
import zipfile
from pathlib import Path


RELEASES = "https://api.github.com/repos/godotengine/godot-builds/releases?per_page=100"
TAG = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?-(stable|rc\d*|beta\d*|alpha\d*|dev\d*)$")
STATUS_RANK = {"dev": 0, "alpha": 1, "beta": 2, "rc": 3, "stable": 4}


def _xdg(name: str, default: str) -> Path:
    return Path(os.environ.get(name) or Path.home() / default)


def places() -> dict:
    data, conf, cache = _xdg("XDG_DATA_HOME", ".local/share"), _xdg("XDG_CONFIG_HOME", ".config"), _xdg("XDG_CACHE_HOME", ".cache")
    return {"home": data / "huginn" / "godot", "apps": data / "applications", "bin": Path.home() / ".local" / "bin",
            "templates": data / "godot" / "export_templates", "config": conf / "huginn" / "godot.json",
            "cache": cache / "huginn" / "godot-releases.json", "projects": conf / "godot" / "projects.cfg"}


def arch() -> str:
    m = platform.machine().lower()
    return "arm64" if m in ("aarch64", "arm64") else "x86_64"


def parse_tag(tag: str):
    """{"major", "minor", "patch", "status", "stable", "order"} of a release tag like 4.3-stable or 4.4-rc2; None if it isn't one."""
    m = TAG.match(tag or "")
    if not m:
        return None
    major, minor, patch, extra = (int(x) if x else 0 for x in m.groups()[:4])
    status = m.group(5)
    kind = re.match(r"[a-z]+", status).group(0)
    n = int(re.sub(r"\D", "", status) or 0)
    return {"major": major, "minor": minor, "patch": patch, "status": status, "stable": kind == "stable",
            "order": (major, minor, patch, extra, STATUS_RANK[kind], n)}


def version_name(tag: str) -> str:
    """4.3-stable → 4.3; 4.4-rc2 → 4.4 RC 2; 4.5-dev3 → 4.5 dev 3."""
    t = parse_tag(tag)
    if not t:
        return tag
    base = tag.split("-")[0]
    if t["stable"]:
        return base
    kind = re.match(r"[a-z]+", t["status"]).group(0)
    n = re.sub(r"\D", "", t["status"])
    return f"{base} {kind.upper() if kind == 'rc' else kind}{' ' + n if n else ''}"


def editor_asset(tag: str, names, dotnet: bool, cpu: str = None):
    """The editor's zip among a release's files: Linux, this kind of processor, standard or .NET."""
    cpu = cpu or arch()
    t = re.escape(tag)
    if dotnet:
        pats = [rf"^Godot_v{t}_mono_linux_{cpu}\.zip$"] + ([rf"^Godot_v{t}_mono_linux\.64\.zip$", rf"^Godot_v{t}_mono_x11_64\.zip$"] if cpu == "x86_64" else [])
    else:
        pats = [rf"^Godot_v{t}_linux\.{cpu}\.zip$"] + ([rf"^Godot_v{t}_linux\.64\.zip$", rf"^Godot_v{t}_x11\.64\.zip$"] if cpu == "x86_64" else [])
    for p in pats:
        hit = next((n for n in names if re.match(p, n)), None)
        if hit:
            return hit
    return None


def parse_releases(data, cpu: str = None) -> list:
    """GitHub's releases → [{"tag", "name", "major", "minor", "stable", "date", "editions": {"standard"|"dotnet": {"url", "size",
    "file"}}, "templates": {...}, "sums": url}], newest first. Releases without sums, or without a Linux editor, are left out."""
    out = []
    for rel in data if isinstance(data, list) else []:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "")
        t = parse_tag(tag)
        if not t:
            continue
        assets = {a.get("name", ""): a for a in rel.get("assets") or [] if isinstance(a, dict)}
        sums = assets.get("SHA512-SUMS.txt")
        if not sums:
            continue
        editions = {}
        for key, dotnet in (("standard", False), ("dotnet", True)):
            name = editor_asset(tag, assets, dotnet, cpu)
            if name:
                editions[key] = {"file": name, "url": assets[name].get("browser_download_url", ""), "size": int(assets[name].get("size") or 0)}
        if not editions:
            continue
        templates = {}
        for key, name in (("standard", f"Godot_v{tag}_export_templates.tpz"), ("dotnet", f"Godot_v{tag}_mono_export_templates.tpz")):
            if name in assets:
                templates[key] = {"file": name, "url": assets[name].get("browser_download_url", ""), "size": int(assets[name].get("size") or 0)}
        out.append(dict(t, tag=tag, name=version_name(tag), date=str(rel.get("published_at") or "")[:10], editions=editions,
                        templates=templates, sums=sums.get("browser_download_url", "")))
    out.sort(key=lambda r: r["order"], reverse=True)
    for r in out:
        r.pop("order", None)
    return out


def _get(url: str, timeout: float = 30):
    import urllib.request
    if not url.startswith("https://"):
        raise ValueError("Only https addresses are used.")
    req = urllib.request.Request(url, headers={"User-Agent": "Huginn-Godot-Manager", "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(req, timeout=timeout)                 # noqa: S310  (https, GitHub's)


def sum_for(text: str, file: str) -> str:
    """The SHA-512 a SHA512-SUMS.txt gives for one file ("" if it doesn't)."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == file and re.fullmatch(r"[0-9a-fA-F]{128}", parts[0]):
            return parts[0].lower()
    return ""


def download(url: str, dest: Path, expect: str, progress=None, stop=None, get=_get) -> None:
    """Download to dest, checking it against its SHA-512 as it comes; a wrong or stopped download leaves nothing."""
    h, got = hashlib.sha512(), 0
    try:
        with get(url, 60) as resp, open(dest, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            while True:
                if stop is not None and stop.is_set():
                    raise InterruptedError("Stopped.")
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
        if h.hexdigest() != expect:
            raise ValueError("The download didn't match Godot's checksum, so it wasn't kept. Try again.")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise


def safe_extract(z: zipfile.ZipFile, into: Path) -> list:
    """Unpack a zip, refusing anything that would land outside `into`. Returns the files' paths inside it."""
    base = into.resolve()
    names = []
    for info in z.infolist():
        name = info.filename
        target = (into / name).resolve()
        if name.startswith("/") or ".." in Path(name).parts or not (target == base or base in target.parents):
            raise ValueError("The archive has a file that would land outside its folder, so it wasn't installed.")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError("The archive has a link in it, so it wasn't installed.")
        names.append(name)
    z.extractall(into)
    return names


def find_editor(names: list) -> str:
    """The editor itself among an unpacked zip's files: Godot_v… with no extension past its processor."""
    hits = [n for n in names if not n.endswith("/") and "GodotSharp/" not in n
            and re.match(r"^Godot_v[^/]*\.(x86_64|arm64|64)$", Path(n).name)]
    return min(hits, key=len) if hits else ""


def ident(tag: str, edition: str) -> str:
    return tag + ("-dotnet" if edition == "dotnet" else "")


OFFLINE = 75                                              # (EX_TEMPFAIL: the first start tries again later)


def net_words(err: Exception) -> tuple:
    """(offline, plain words) for a fetch from GitHub that failed."""
    if isinstance(err, urllib.error.HTTPError):
        if err.code in (403, 429):
            return False, "GitHub is limiting how often it's asked. Try again in a few minutes."
        if err.code >= 500:
            return False, "GitHub isn't answering properly right now. Try again later."
        return False, f"GitHub answered {err.code} ({err.reason})."
    inner = getattr(err, "reason", None)
    inner = inner if isinstance(inner, BaseException) else err
    text = str(inner).lower()
    if isinstance(inner, socket.gaierror) or "name resolution" in text or "name or service" in text \
            or (isinstance(inner, OSError) and inner.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.ECONNREFUSED)) \
            or "unreachable" in text:
        return True, "This computer isn't online."
    if isinstance(inner, (TimeoutError, socket.timeout)) or "timed out" in text:
        return False, "GitHub took too long to answer."
    return False, str(inner)[:200]


def install_release(rel: dict, edition: str, home: Path, get=None, progress=None, stop=None) -> str:
    """One of Godot's builds into home/<id>: downloaded, checked against the release's SHA-512 sums, unpacked (only
    inside the folder), with huginn-godot.json saying what it is. Returns the id. Raises on any problem, leaving
    nothing half made."""
    from huginn_store import _set_mode, replace_directory

    get = get or _get
    if not TAG.fullmatch(rel["tag"]):
        raise ValueError("That isn't a Godot release.")
    job = ident(rel["tag"], edition)
    dest = home / job
    replace_directory(dest, wait=5)
    work = None
    try:
        asset = rel["editions"][edition]
        with get(rel["sums"], 20) as r:
            expect = sum_for(r.read().decode("utf-8", "replace"), asset["file"])
        if not expect:
            raise ValueError("Godot's checksums don't list this download, so it wasn't installed.")
        home.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f".{job}.unpacking-", dir=home))
        part = work / "editor.zip"
        download(asset["url"], part, expect, (lambda got, total: progress(got / total * 0.95 if total else 0.0)) if progress else None, stop, get)
        staging = work / "editor"
        staging.mkdir()
        with zipfile.ZipFile(part) as z:
            names = safe_extract(z, staging)
        editor = find_editor(names)
        if not editor or not (staging / editor).is_file():
            raise ValueError("The download has no Godot editor in it.")
        with (staging / editor).open("rb") as file:
            _set_mode(file.fileno(), 0o755)
        (staging / "huginn-godot.json").write_text(json.dumps({"tag": rel["tag"], "edition": edition, "bin": editor}), encoding="utf-8")
        replace_directory(dest, staging, wait=5)
        return job
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def write_entries(p: dict, default: str = "") -> None:
    """Each version here in the app list, and the default ones as commands. Raises OSError."""
    have = installed(p["home"])
    p["apps"].mkdir(parents=True, exist_ok=True)
    mine = {f"huginn-godot-{v['id']}.desktop": desktop_entry(v) for v in have}
    for old in p["apps"].glob("huginn-godot-*.desktop"):
        if old.name not in mine:
            old.unlink(missing_ok=True)
    for name, text in mine.items():
        (p["apps"] / name).write_text(text, encoding="utf-8")
    link_defaults(have, default or (have[0]["id"] if have else ""), p["bin"])


def fetch_newest(p: dict = None, get=None, log=print, entries: bool = True) -> str:
    """The newest stable Godot (standard edition, for this processor) into Godot Manager's folder, unless a stable one
    is already there; then its launcher and the `godot` command. Returns its id."""
    p = p or places()
    have = [v for v in installed(p["home"]) if v["stable"]]
    if have:
        vid = have[0]["id"]
    else:
        with (get or _get)(RELEASES + "&page=1", 20) as r:
            rels = parse_releases(json.loads(r.read().decode("utf-8")))
        rel = next((x for x in rels if x["stable"] and "standard" in x["editions"]), None)
        if not rel:
            raise ValueError("Godot's releases have no stable build for this computer.")
        log(f"Getting Godot {rel['name']}…")
        vid = install_release(rel, "standard", p["home"], get)
        log(f"Godot {rel['name']} is installed.")
    if entries:
        write_entries(p, load_config(p["config"]).get("default", "") or vid)
    return vid


def installed(home: Path = None) -> list:
    """The versions here, newest first: {"id", "tag", "name", "edition", "bin", "major", "minor", "stable"}."""
    from huginn_store import replace_directory

    home = home or places()["home"]
    for backup in home.glob(".*.rollback-tool"):
        name = backup.name[1:].removesuffix(".rollback-tool")
        if TAG.fullmatch(name.removesuffix("-dotnet")):
            try:
                replace_directory(home / name)
            except OSError:
                continue
    out = []
    try:
        folders = [p for p in home.iterdir() if p.is_dir() and not p.name.startswith(".")]
    except OSError:
        return []
    for p in folders:
        try:
            meta = json.loads((p / "huginn-godot.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        t = parse_tag(str(meta.get("tag") or ""))
        binary = p / str(meta.get("bin") or "")
        if not t or not binary.is_file() or ident(meta["tag"], meta.get("edition", "")) != p.name:
            continue
        out.append({"id": p.name, "tag": meta["tag"], "name": version_name(meta["tag"]), "edition": meta.get("edition", "standard"),
                    "bin": str(binary), "major": t["major"], "minor": t["minor"], "stable": t["stable"], "order": t["order"],
                    "folder": str(p)})
    out.sort(key=lambda r: (r["order"], r["edition"] == "standard"), reverse=True)
    return out


def load_config(path: Path = None) -> dict:
    try:
        cfg = json.loads((path or places()["config"]).read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict, path: Path = None) -> None:
    import huginn_store
    huginn_store.write_json(path or places()["config"], cfg, mode=None, indent=1)


def pick_for(major: int, dotnet: bool, minor: int = None, have: list = None, default: str = None) -> dict:
    """Which installed version a project of this Godot (major, and minor when known; C# or not) opens in: the default
    when it fits, else the same minor version, else the nearest newer one of the same major, else the newest of it."""
    have = installed() if have is None else have
    default = load_config().get("default", "") if default is None else default
    fits = [v for v in have if v["major"] == major and (v["edition"] == "dotnet") == bool(dotnet)]
    if not fits:
        return {}
    d = next((v for v in fits if v["id"] == default), None)
    if d and (minor is None or d["minor"] == minor):
        return d
    if minor is not None:
        same = [v for v in fits if v["minor"] == minor]
        if same:
            return next((v for v in same if v["stable"]), same[0])
        newer = sorted((v for v in fits if v["minor"] > minor), key=lambda v: v["order"])
        if newer:
            return next((v for v in newer if v["stable"]), newer[0])
    return d or next((v for v in fits if v["stable"]), fits[0])


def desktop_entry(v: dict) -> str:
    dotnet = " .NET" if v["edition"] == "dotnet" else ""
    return ("[Desktop Entry]\nType=Application\n"
            f"Name=Godot {v['name']}{dotnet}\n"
            f"Comment=The Godot editor, {v['tag']}{dotnet} (from Godot Manager)\n"
            f'Exec="{v["bin"]}" --project-manager\n'
            "Icon=huginn-godot\nCategories=Development;IDE;\nKeywords=godot;game;engine;gdscript;\n"
            "StartupWMClass=Godot\nX-Huginn-Godot=" + v["id"] + "\n")


def link_defaults(have: list, default: str, bin_dir: Path) -> None:
    """~/.local/bin/godot (the default), godot4 and godot3 (the default, or the newest, of each), godot-mono (.NET)."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    std = [v for v in have if v["edition"] == "standard"]
    net = [v for v in have if v["edition"] == "dotnet"]
    d = next((v for v in have if v["id"] == default), None)
    wanted = {"godot": d or (std[0] if std else None),
              "godot4": next((v for v in std if v["major"] == 4 and v["id"] == default), next((v for v in std if v["major"] == 4 and v["stable"]), None)),
              "godot3": next((v for v in std if v["major"] == 3 and v["id"] == default), next((v for v in std if v["major"] == 3 and v["stable"]), None)),
              "godot-mono": next((v for v in net if v["id"] == default), net[0] if net else None)}
    home = places()["home"].resolve()
    for name, v in wanted.items():
        link = bin_dir / name
        if link.is_symlink() or link.exists():
            try:
                theirs = not link.is_symlink() or home not in Path(os.readlink(link)).resolve().parents
            except OSError:
                theirs = True
            if theirs:
                continue                                  # a godot that isn't ours: left alone
            link.unlink()
        if v:
            link.symlink_to(v["bin"])


def read_project(folder: Path) -> dict:
    """A project's name, the Godot it's for (major, minor), C# or not, and its icon, from its project.godot."""
    try:
        text = (folder / "project.godot").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    name = re.search(r'^config/name="((?:[^"\\]|\\.)*)"', text, re.M)
    feats = re.search(r"^config/features=PackedStringArray\(([^)]*)\)", text, re.M)
    cfgv = re.search(r"^config_version\s*=\s*(\d+)", text, re.M)
    icon = re.search(r'^config/icon="res://([^"]+)"', text, re.M)
    major, minor = (3, None) if cfgv and int(cfgv.group(1)) <= 4 else (4, None)
    if feats:
        ver = re.search(r'"(\d+)\.(\d+)"', feats.group(1))
        if ver:
            major, minor = int(ver.group(1)), int(ver.group(2))
    dotnet = any(folder.glob("*.csproj")) or any(folder.glob("*.sln")) or "[dotnet]" in text or '"C#"' in text
    icon_path = folder / icon.group(1) if icon and ".." not in icon.group(1) else None
    return {"path": str(folder), "name": (name.group(1) if name else folder.name).replace('\\"', '"'), "major": major, "minor": minor,
            "dotnet": dotnet, "icon": icon_path.as_uri() if icon_path and icon_path.is_file() and icon_path.suffix.lower() in (".svg", ".png", ".jpg", ".webp") else "",
            "godotVersion": f"{major}.{minor}" if minor is not None else f"{major}"}


def known_projects(cfg_file: Path = None) -> list:
    """The project folders Godot 4's project manager lists (projects.cfg)."""
    try:
        text = (cfg_file or places()["projects"]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for m in re.finditer(r'^\[(?:"(.+)"|(.+))\]\s*$', text, re.M):
        p = (m.group(1) or m.group(2)).strip()
        if p.startswith("/"):
            out.append(p)
    return out


# ---------------------------------------------------------------------------------------------- the demo
def demo_releases() -> list:
    def rel(tag, date, mono=True, templates=True):
        assets = [{"name": "SHA512-SUMS.txt", "browser_download_url": f"https://example.invalid/{tag}/SHA512-SUMS.txt"},
                  {"name": f"Godot_v{tag}_linux.x86_64.zip", "size": 59 << 20, "browser_download_url": "https://example.invalid/e.zip"}]
        if mono:
            assets.append({"name": f"Godot_v{tag}_mono_linux_x86_64.zip", "size": 74 << 20, "browser_download_url": "https://example.invalid/m.zip"})
        if templates:
            assets.append({"name": f"Godot_v{tag}_export_templates.tpz", "size": 1050 << 20, "browser_download_url": "https://example.invalid/t.tpz"})
        return {"tag_name": tag, "published_at": date + "T12:00:00Z", "assets": assets}
    return [rel("4.5-beta3", "2026-11-20"), rel("4.4.1-stable", "2026-09-02"), rel("4.4-stable", "2026-06-03"),
            rel("4.3-stable", "2025-08-15"), rel("4.2.2-stable", "2025-04-17"), rel("3.6.1-stable", "2025-03-10", mono=True)]


DEMO_INSTALLED = [
    {"id": "4.4.1-stable", "tag": "4.4.1-stable", "name": "4.4.1", "edition": "standard", "bin": "/demo/4.4.1/godot", "major": 4, "minor": 4,
     "stable": True, "order": (4, 4, 1, 0, 4, 0)},
    {"id": "3.6.1-stable", "tag": "3.6.1-stable", "name": "3.6.1", "edition": "standard", "bin": "/demo/3.6.1/godot", "major": 3, "minor": 6,
     "stable": True, "order": (3, 6, 1, 0, 4, 0)},
]
DEMO_PROJECTS = [
    {"path": "/home/astrid/Godot/Lantern Keeper", "name": "Lantern Keeper", "major": 4, "minor": 4, "dotnet": False, "icon": "", "godotVersion": "4.4"},
    {"path": "/home/astrid/Godot/Tide Pool", "name": "Tide Pool", "major": 4, "minor": 3, "dotnet": True, "icon": "", "godotVersion": "4.3"},
    {"path": "/home/astrid/Godot/Old Jam Game", "name": "Old Jam Game", "major": 3, "minor": 6, "dotnet": False, "icon": "", "godotVersion": "3.6"},
]


def fetch_main(argv: list) -> int:
    """--fetch-newest [--into DIR]: for the installer (as nobody, into a folder of its own) and the first start (as the
    person). Never as root."""
    if os.geteuid() == 0:
        print("huginn_godot: not as root", file=sys.stderr)
        return 2
    p = places()
    entries = True
    if argv[:1] == ["--into"] and len(argv) == 2:
        into = Path(argv[1])
        p = dict(p, home=into / "huginn" / "godot", config=into / "godot.json")
        entries = False
    elif argv:
        print("usage: huginn_godot.py --fetch-newest [--into DIR]", file=sys.stderr)
        return 2
    try:
        fetch_newest(p, entries=entries)
        return 0
    except Exception as err:                               # noqa: BLE001
        offline, words = net_words(err)
        print(f"Godot couldn't be fetched: {words}", file=sys.stderr)
        return OFFLINE if offline else 1


if __name__ == "__main__" and sys.argv[1:2] == ["--fetch-newest"]:
    # The installer and First Start use -I. Only trust the installed apps directory for huginn_store.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sys.exit(fetch_main(sys.argv[2:]))
