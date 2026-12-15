#!/usr/bin/env python3
"""Huginn OS updates itself: the shell, every app, the look, the helpers and system files, and the compositor, from
the branch it was built from, without a new installation.

What an update is. Huginn OS's own parts are files from one source tree (this repository): shell/ and apps/, the
system files under config/overlay/, the look made from tokens/, and the compositor. The image puts them in place
when it is built; this does the same on a running system, from a newer commit of the same branch:

    look     which commit this system is (/usr/share/huginn-os/SOURCE) against the branch's newest (GitHub's API)
    stage    fetch that commit's tree, check it (every Python file compiles, the pieces are all there), work out
             what would change, and install any Ubuntu packages its lists name that this computer lacks
    apply    put it in place: at the next start-up before the sign-in screen (so nothing changes under a running
             app), or at once when asked. Everything replaced is kept, so "back" undoes it whole.

What it will not touch: your files; settings you changed (a few system settings files, listed in YOURS, are only
replaced while they are still exactly what Huginn OS put there); Ubuntu's packages (Software Update's System part).
The compositor is a compiled program: it is replaced only when the tree carries a ready-built one for exactly its
compositor sources (prebuilt/), else it is left as it is and that is said. Huginn's Qt look (qt/: the platform
theme and widget style other apps' Qt loads) is the same, and also only for the Qt this system has.

Trust: the tree is fetched over HTTPS from the one repository and branch named in a root-owned file, by commit, and
nothing else is asked. It is not signed: this trusts GitHub and whoever can push to that branch. An update can't point
the system at another repository, and at another branch only as ALLOWED_MOVES says (keep_origin, audit F08). That stops
a wrong or careless config/update.conf, not a hostile commit: the version being installed runs its own code as root.

Run as root by /usr/libexec/huginn-os-update (Software Update asks through pkexec; a timer stages on its own).
Every function takes the root folder it works in, so the tests run it on a made-up system as an ordinary user.
"""
from __future__ import annotations

import fcntl
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE_DIR = "var/lib/huginn-os-update"
SOURCE = "usr/share/huginn-os/SOURCE"
MANIFEST = "usr/share/huginn-os/files.json"
MAX_TREE = 600 * 1024 * 1024                  # a fetched tree, packed
MAX_FILE = 200 * 1024 * 1024                  # one file in it
# Settings files that are yours once you (or Settings) change them: replaced only while unchanged.
YOURS = ("etc/xdg/", "etc/sddm.conf.d/", "etc/huginn/signin.conf", "etc/default/", "etc/netplan/", "etc/NetworkManager/", "etc/sysctl.d/", "etc/skel/", "etc/gtk-3.0/", "etc/gtk-4.0/",
         "var/lib/flatpak/overrides/")
# Where a system gets its updates is its own, not the update's: the repository never changes, and the branch only like this.
ALLOWED_MOVES = {"huginn-os": "stable"}
RENAMED = {"Valkyrii070/HuginnOS": "Valkyrii070/SunnaOS"}          # one repository under its old and new name (GitHub answers to both)
NEEDED = ("apps/huginn_app.py", "apps/qml", "shell/qml", "tokens/tokens.json", "tokens/gen_theme.py", "config/overlay/usr/bin/huginn-session", "config/package-lists")


# The installation drive's own pieces. The installer deletes these files from the system it installs (and purges
# casper): the live session's polkit rule lets its account do anything without a password. Updates run only on installed
# systems (is_live), so they never put these back, though the tree's overlay and package lists carry them for the image.
LIVE_ONLY = ("usr/share/applications/huginn-installer.desktop", "usr/share/polkit-1/actions/org.huginn.installer.policy",
             "etc/polkit-1/rules.d/49-huginn-live-installer.rules", "usr/libexec/huginn-install-engine", "etc/casper.conf",
             "etc/systemd/system/huginn-live-session.service", "etc/systemd/system/display-manager.service.wants/huginn-live-session.service",
             "usr/libexec/huginn-live-session")
# what systems installed before kept of the live session's sign-in (it signed in without a password whenever casper was
# on the command line): taken away by the updater's regular look
LIVE_LEFTOVERS = ("etc/systemd/system/display-manager.service.wants/huginn-live-session.service",
                  "etc/systemd/system/huginn-live-session.service", "usr/libexec/huginn-live-session")


def drop_live_leftovers(root) -> list:
    """The live session's sign-in pieces, taken off an installed system. Returns what went."""
    root, gone = Path(root), []
    if is_live(root):
        return gone
    for rel in LIVE_LEFTOVERS:
        f = root / rel
        if f.is_symlink() or f.is_file():
            f.unlink()
            gone.append(rel)
    return gone
LIVE_ONLY_PACKAGES = ("casper",)


class Problem(Exception):
    """Something that stops an update, said in words for the person at the computer."""


def fetch(url: str, timeout: float = 60, cap: int = 8 * 1024 * 1024) -> bytes:
    if not url.startswith("https://"):                       # no switch turns this off: tests hand stage() their own get (F01)
        raise Problem("Updates are only fetched over HTTPS.")
    req = urllib.request.Request(url, headers={"User-Agent": "Huginn-OS-Update", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as reply:      # noqa: S310 (checked above)
            data = reply.read(cap + 1)
    except urllib.error.HTTPError as err:
        raise Problem(f"GitHub answered {err.code} for the update." + (" Too many checks from this network in the last hour: it will try again later." if err.code in (403, 429) else "")) from err
    except (OSError, urllib.error.URLError) as err:
        raise Problem(f"The update server couldn't be reached ({getattr(err, 'reason', err)}).") from err
    if len(data) > cap:
        raise Problem("The update is larger than anything Sunna OS should be: it wasn't fetched.")
    return data


def run(argv: list, timeout: float = 1800, env: dict = None) -> tuple:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C.UTF-8", **(env or {})})
        return done.returncode, (done.stdout or "") + (done.stderr or "")
    except FileNotFoundError:
        return 127, f"{argv[0]} isn't installed"
    except subprocess.TimeoutExpired:
        return 124, f"{argv[0]} took too long"
    except OSError as err:
        return 126, str(err)


# ------------------------------------------------------------------------------------------------ what this system is
def read_pairs(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition(":")
            if sep and k.strip() and not k.lstrip().startswith("#"):
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def repo_of(url: str) -> str:
    m = re.fullmatch(r"https://github\.com/([A-Za-z0-9][\w.-]*/[\w.-]+?)(?:\.git)?/?", url or "")
    return m.group(1) if m else ""


def source(root) -> dict:
    """{repo ("owner/name"), branch, commit, date} for the system under `root` ("" where it doesn't say)."""
    got = read_pairs(Path(root) / SOURCE)
    branch = got.get("branch", "")
    return {"repo": repo_of(got.get("repo", "")), "branch": branch if re.fullmatch(r"[\w./-]{1,100}", branch) and ".." not in branch else "",
            "commit": got.get("commit", "") if re.fullmatch(r"[0-9a-f]{40}", got.get("commit", "")) else "", "date": got.get("date", "")[:10]}


def write_source(root, repo: str, branch: str, commit: str, date: str) -> None:
    _put(f"repo: https://github.com/{repo}.git\nbranch: {branch}\ncommit: {commit}\ndate: {date}\n".encode(), Path(root) / SOURCE, 0o644)


def state_dir(root) -> Path:
    return Path(root) / STATE_DIR


def load_state(root) -> dict:
    try:
        got = json.loads((state_dir(root) / "state.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _store():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import huginn_store
    return huginn_store


def save_state(root, **changes) -> dict:
    st = load_state(root)
    st.update(changes)
    _store().write_json(state_dir(root) / "state.json", st, mode=0o644, indent=1)
    return st


def is_live(root) -> bool:
    """The system started from the installation drive: it is thrown away at shutdown, so it isn't updated."""
    return (Path(root) / "cdrom/casper").is_dir() or (Path(root) / "run/live/medium").exists() or (Path(root) / "rofs").is_dir()


def auto_wanted(root) -> bool:
    """Staging on its own is on unless /etc/huginn/os-update.conf says `auto: no`."""
    return read_pairs(Path(root) / "etc/huginn/os-update.conf").get("auto", "yes").lower() not in ("no", "off", "false", "0")


# ------------------------------------------------------------------------------------------------ what there is to have
def latest(have: dict, get=fetch) -> dict:
    """The branch's newest commit: {sha, date, title}. A Problem when this system doesn't say where it came from."""
    if not have.get("repo") or not have.get("branch"):
        raise Problem("This system doesn't say which version of Sunna OS it is (it was installed before updates could do this). Install the newest image once; after that it keeps itself up to date.")
    try:
        head = json.loads(get(f"https://api.github.com/repos/{have['repo']}/commits/{have['branch']}"))
        sha = head["sha"]
        date = head["commit"]["committer"]["date"][:10]
        title = head["commit"]["message"].splitlines()[0][:160]
    except (ValueError, KeyError, TypeError, IndexError) as err:
        raise Problem("The update server's answer couldn't be read.") from err
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise Problem("The update server's answer couldn't be read.")
    return {"sha": sha, "date": date, "title": title}


def whats_new(have: dict, sha: str, get=fetch, cap: int = 30) -> list:
    """The titles of the changes between this system's commit and `sha`, newest first ([] when it can't be told)."""
    if not have.get("commit"):
        return []
    try:
        cmp = json.loads(get(f"https://api.github.com/repos/{have['repo']}/compare/{have['commit']}...{sha}"))
        titles = [str(c["commit"]["message"]).splitlines()[0][:160] for c in cmp.get("commits", []) if isinstance(c, dict)]
    except (Problem, ValueError, KeyError, TypeError, IndexError):
        return []
    return titles[::-1][:cap]


def look(root, get=fetch) -> dict:
    """{have, latest, waiting (a newer version exists), skipped (it is the one this system went back from, so it
    isn't taken without being asked for), staged (sha or ""), news: [titles]} for the system under `root`."""
    have, st = source(root), load_state(root)
    new = latest(have, get)
    waiting = new["sha"] != have["commit"] and not (have["date"] and new["date"] < have["date"])
    return {"have": have, "latest": new, "waiting": waiting, "skipped": waiting and new["sha"] == st.get("skip"), "staged": st.get("staged", {}).get("sha", "") if isinstance(st.get("staged"), dict) else "",
            "news": whats_new(have, new["sha"], get) if waiting else []}


# ------------------------------------------------------------------------------------------------ fetching and checking
def unpack(data: bytes, dest: Path) -> None:
    """A tree as GitHub packs it (one top folder), unpacked into `dest`: plain files and folders only, none of them
    outside it, none absurdly large."""
    dest.mkdir(parents=True, exist_ok=True)
    try:
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except (tarfile.TarError, OSError, EOFError) as err:
        raise Problem("What was fetched isn't an update (it couldn't be unpacked).") from err
    total = 0
    with tar:
        try:
            members = tar.getmembers()
        except (tarfile.TarError, OSError, EOFError) as err:
            raise Problem("What was fetched isn't an update (it couldn't be unpacked).") from err
        for m in members:
            name = m.name.split("/", 1)[1] if "/" in m.name else ""
            parts = Path(name).parts
            if not name or name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                continue
            if m.isfile() and m.size > MAX_FILE:
                raise Problem("The update holds a file larger than anything Sunna OS should: it wasn't used.")
            total += m.size
            if total > 4 * MAX_TREE:
                raise Problem("The update is larger than anything Sunna OS should be: it wasn't used.")
            target = dest / name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            with open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)


APP_DIR = "usr/share/huginn-apps"
FORGE_PACKAGES = ("forge_core", "forge_qml", "forge_gtk")
FORGE_DESTINATIONS = tuple(f"{APP_DIR}/{name}/" for name in FORGE_PACKAGES)


def _checked_path(root: Path, rel: str) -> Path:
    """Staged trees and installed files are root-owned. Recheck saved paths on apply and rollback."""
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts:
        raise Problem(f"Unsafe update path: {rel}")
    if str(path) in ("apps", APP_DIR) or str(path).startswith(("apps/", *FORGE_DESTINATIONS)):
        here = root
        for part in path.parts:
            here /= part
            if here.is_symlink():
                raise Problem(f"An app path is a symbolic link: {rel}")
    return root / path


def forge_files(root: Path, folder: str):
    """Only regular Python sources in the three packages, relative to the apps directory."""
    base = _checked_path(root, folder)
    for package in FORGE_PACKAGES:
        start = base / package
        if start.is_symlink() or not start.is_dir():
            continue
        pending = [start]
        while pending:
            for entry in pending.pop().iterdir():
                if entry.name == "__pycache__" or entry.is_symlink():
                    continue
                if entry.is_dir():
                    pending.append(entry)
                elif entry.name.endswith(".py") and entry.is_file():
                    yield entry.relative_to(base)


def install_forge(kit: Path, root: Path) -> None:
    """The image and Software Update must agree on both layout and permissions."""
    for rel in forge_files(kit, "apps"):
        dest = _checked_path(root, f"{APP_DIR}/{rel}")
        _store().write_bytes(dest, (kit / "apps" / rel).read_bytes(), mode=0o755)


def check_kit(kit: Path) -> list:
    """What is wrong with a tree, as sentences ([] when it can be installed): its pieces, its Python, its numbers."""
    kit, bad = Path(kit), []
    for rel in NEEDED:
        if not (kit / rel).exists():
            bad.append(f"it has no {rel}")
    if bad:
        return bad
    sources = []
    for folder in ("apps", "shell", "tokens"):
        sources.extend((kit / folder).glob("*.py"))
    sources.extend(kit / "apps" / rel for rel in forge_files(kit, "apps"))
    for py in sorted(sources):
        try:
            compile(py.read_bytes(), str(py), "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as err:
            bad.append(f"{py.relative_to(kit)} doesn't compile ({getattr(err, 'msg', err)}, line {getattr(err, 'lineno', '?')})")
    try:
        if not isinstance(json.loads((kit / "tokens/tokens.json").read_text(encoding="utf-8")), dict):
            bad.append("tokens/tokens.json isn't what the look is made from")
    except (OSError, ValueError):
        bad.append("tokens/tokens.json can't be read")
    return bad[:12]


def channel(kit: Path) -> dict:
    """config/update.conf in a tree, as written: {repo (an address), branch}, "" where it doesn't say. Only a request:
    keep_origin() decides."""
    got = read_pairs(Path(kit) / "config/update.conf")
    return {"repo": got.get("repo", ""), "branch": got.get("branch", "")}


def keep_origin(have: dict, asked: dict) -> tuple:
    """Where a system that gets its updates from `have` (source()) gets them after a version whose tree asks for
    `asked` (channel()): (branch, what to tell the person, or ""). The repository is always `have`'s. A branch is only
    taken when ALLOWED_MOVES has that move, and never along with another repository."""
    if not have["repo"] or not have["branch"]:                     # (it doesn't say where it's from: an update doesn't settle that)
        return have["branch"], ""
    repo, branch = repo_of(asked["repo"]), asked["branch"]
    same = not asked["repo"] or (repo and RENAMED.get(repo, repo) == RENAMED.get(have["repo"], have["repo"]))
    if same and branch in ("", have["branch"]):
        return have["branch"], ""
    if same and ALLOWED_MOVES.get(have["branch"]) == branch:
        return branch, ""
    to = re.sub(r"[^\x20-\x7e]", "?", (branch or have["branch"]) if same else f"{repo or asked['repo']} ({branch or 'no branch named'})")[:160]
    return have["branch"], f"This update asked to move to {to} for later updates; it wasn't moved. This computer still gets its updates from {have['repo']} ({have['branch']})."


def hold_origin(root, before: dict) -> str:
    """After a version's own copy of this program installed it: put back the repository and branch it found (`before`)
    unless the change is one this copy allows. Returns what to tell the person, or ""."""
    now = source(root)
    if not before["repo"] or not before["branch"]:
        return ""
    branch, refused = keep_origin(before, {"repo": f"https://github.com/{now['repo']}" if now["repo"] else "nowhere", "branch": now["branch"]})
    if (now["repo"], now["branch"]) != (before["repo"], branch):
        write_source(root, before["repo"], branch, now["commit"], now["date"])
    if refused:
        st = load_state(root)
        applied = st.get("applied")
        save_state(root, problem=refused, **({"applied": dict(applied, refused=refused)} if isinstance(applied, dict) else {}))
    return refused


def not_moved(st: dict) -> str:
    """What to keep telling the person about the version in place: that it asked for updates from elsewhere ("" if not)."""
    applied = st.get("applied")
    return str(applied.get("refused") or "") if isinstance(applied, dict) and not applied.get("undone") else ""


FOREIGN_ARCHES = ("i386",)                    # second architectures a tree may ask for (config/multiarch.list)


def multiarch_packages(kit: Path) -> list:
    """config/multiarch.list: packages that need the i386 architecture added first (Steam and its 32-bit libraries)."""
    return listed_packages(kit, only_multiarch=True)


def listed_packages(kit: Path, only_multiarch: bool = False) -> list:
    names = set()
    lists = [] if only_multiarch else sorted((Path(kit) / "config/package-lists").glob("*.list"))
    for f in lists + [Path(kit) / "config/multiarch.list"]:
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            word = line.split("#", 1)[0].split()
            if word and re.fullmatch(r"[a-z0-9][a-z0-9+.:-]+", word[0]):
                names.add(word[0])
    return sorted(names)


def kept_out() -> set:
    """Packages of the included apps left out when installing (huginn_included): not brought back by an update."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import huginn_included
        return huginn_included.kept_out_packages("/")
    except Exception:                                             # noqa: BLE001  (an older system: nothing was left out)
        return set()


def missing_packages(kit: Path, runner=run) -> list:
    """The packages the tree's lists name that this computer doesn't have installed (less those of apps left out)."""
    out = kept_out()
    want = [p for p in listed_packages(kit) if p not in LIVE_ONLY_PACKAGES and p not in out]
    # (binary:Package names a second architecture's package with it, libvulkan1:i386, and this one's without)
    code, out = runner(["dpkg-query", "-W", "-f", "${binary:Package} ${db:Status-Status}\n"] + want, 120)
    have = {line.split()[0] for line in out.splitlines() if line.endswith(" installed")}
    return [p for p in want if p not in have and p.removesuffix(":amd64") not in have]


def install_packages(kit: Path, need: list, runner=run, log=print) -> None:
    """Install the packages a version needs. Those that need a second architecture get it added first (and taken away
    again if the install fails and nothing of that architecture is installed). Raises Problem when they can't go in."""
    added = []
    multi = set(multiarch_packages(kit))
    arches = {p.rsplit(":", 1)[1] for p in need if ":" in p}
    if multi & set(need):
        arches |= set(FOREIGN_ARCHES)
    if arches:
        bad = sorted(a for a in arches if a not in FOREIGN_ARCHES and a not in ("amd64", "all"))
        if bad:
            raise Problem(f"This version asks for packages of another kind of computer ({', '.join(bad)}). Nothing was changed.")
        code, out = runner(["dpkg", "--print-foreign-architectures"], 60)
        for arch in sorted(arches - {"amd64", "all"} - set(out.split())):
            log(f"Adding the {arch} architecture (32-bit programs, for Steam and older games)")
            code, text = runner(["dpkg", "--add-architecture", arch], 60)
            if code != 0:
                raise Problem(f"The {arch} architecture couldn't be added ({(text.strip().splitlines() or ['dpkg failed'])[-1][:160]}). Nothing was changed.")
            added.append(arch)
    log(f"Installing {len(need)} package{'' if len(need) == 1 else 's'} this version needs: {', '.join(need[:8])}{'…' if len(need) > 8 else ''}")
    runner(["apt-get", "update"], 900)
    code, text = runner(["apt-get", "install", "-y", "--no-install-recommends", "-o", "Dpkg::Options::=--force-confold"] + need, 3600, {"DEBIAN_FRONTEND": "noninteractive"})
    if code != 0:
        for arch in added:                                        # (dpkg refuses while any package of it is installed)
            runner(["dpkg", "--remove-architecture", arch], 60)
        if added:
            runner(["apt-get", "update"], 900)
        raise Problem("This version needs packages that couldn't be installed (" + (text.strip().splitlines() or ["apt failed"])[-1][:200] + "). Nothing was changed.")


# ------------------------------------------------------------------------------------------------ what goes where
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tree_hash(*folders: Path) -> str:
    """One number for the contents of some folders (names and bytes, not dates): the compositor's sources."""
    h = hashlib.sha256()
    for folder in folders:
        for f in sorted(p for p in Path(folder).rglob("*") if p.is_file() and "target" not in p.relative_to(folder).parts and ".git" not in p.parts):
            h.update(str(f.relative_to(folder)).encode() + b"\0" + sha256(f).encode() + b"\n")
    return h.hexdigest()


def make_theme(kit: Path, root: Path, out: Path, runner=run) -> bool:
    """The look's files from the tree's tokens (tokens/gen_theme.py), into `out`. False when it couldn't be made."""
    argv = [sys.executable, str(kit / "tokens/gen_theme.py"), str(kit / "tokens/tokens.json"), str(out)]
    code, _text = runner(argv, 300)
    return code == 0 and (out / "color-schemes").is_dir()


def wanted_files(kit: Path, theme: Path = None) -> dict:
    """{path on the system (no leading slash): (file in the tree, mode)} for everything a tree puts in place."""
    kit, out = Path(kit), {}
    overlay = kit / "config/overlay"
    for f in overlay.rglob("*"):
        if f.is_file() and not f.is_symlink():
            rel = str(f.relative_to(overlay))
            # (git keeps only whether a file can be run; netplan insists its files are the administrator's alone)
            out[rel] = (f, 0o600 if rel.startswith("etc/netplan/") else 0o755 if f.stat().st_mode & 0o111 else 0o644)
    for pattern, where, mode in (("shell/*.py", "usr/share/huginn-shell", 0o755), ("shell/qml/*.qml", "usr/share/huginn-shell/qml", 0o644), ("shell/qml/*.js", "usr/share/huginn-shell/qml", 0o644),
                                 ("apps/*.py", "usr/share/huginn-apps", 0o755), ("apps/qml/*.qml", "usr/share/huginn-apps/qml", 0o644), ("apps/qml/*.png", "usr/share/huginn-apps/qml", 0o644),
                                 ("apps/help/*.md", "usr/share/huginn-apps/help", 0o644),
                                 ("shell/layershell-fallback/org/huginn/layershell/qmldir", "usr/share/huginn-shell/layershell-fallback/org/huginn/layershell", 0o644)):
        for f in kit.glob(pattern):
            out[f"{where}/{f.name}"] = (f, mode)
    for rel in forge_files(kit, "apps"):
        out[f"{APP_DIR}/{rel}"] = (kit / "apps" / rel, 0o755)
    data = kit / "apps/data"
    for f in data.rglob("*") if data.is_dir() else []:
        if f.is_file():
            out[f"usr/share/huginn-apps/data/{f.relative_to(data)}"] = (f, 0o644)
    lhdc = kit / "third_party/lhdc"                                # what huginn-lhdc builds with (no encoder: it downloads Google's)
    for f in lhdc.rglob("*") if lhdc.is_dir() else []:
        if f.is_file():
            out[f"usr/share/huginn/lhdc/{f.relative_to(lhdc)}"] = (f, 0o644)
    out["usr/share/huginn-os/tokens.json"] = (kit / "tokens/tokens.json", 0o644)
    if theme is not None and theme.is_dir():
        for f in (theme / "color-schemes").glob("*.colors"):
            out[f"usr/share/color-schemes/{f.name}"] = (f, 0o644)
        for f in (theme / "gtk").glob("*.css"):
            out[f"usr/share/huginn-os/gtk/{f.name}"] = (f, 0o644)
        for f in (theme / "qml").glob("*"):
            if f.is_file():
                out[f"usr/lib/x86_64-linux-gnu/qt6/qml/org/huginn/tokens/{f.name}"] = (f, 0o644)
        for f in (theme / "qt").glob("*.conf"):
            out[f"usr/share/huginn-os/qt/{f.name}"] = (f, 0o644)
        made = theme / "_made"                                     # the three settings files the image writes from the look
        made.mkdir(exist_ok=True)
        aurora = theme / "color-schemes/HuginnAuroraDark.colors"
        if aurora.is_file() and "etc/xdg/kdeglobals" in out:
            text, keep = aurora.read_text(encoding="utf-8"), []
            on = False
            for line in text.splitlines():
                if line.startswith("[Colors:"):
                    on = True
                elif line.startswith("[General]"):
                    break
                if on:
                    keep.append(line)
            (made / "kdeglobals").write_text(out["etc/xdg/kdeglobals"][0].read_text(encoding="utf-8") + "\n".join(keep) + "\n", encoding="utf-8")
            out["etc/xdg/kdeglobals"] = (made / "kdeglobals", 0o644)
        qt = theme / "qt/HuginnAuroraDark.conf"
        if qt.is_file():                                           # Qt apps' look until the shell writes each person's
            text = qt.read_text(encoding="utf-8")
            (made / "qt.conf").write_text(QT_DEFAULT + text[text.index("[Colours]"):], encoding="utf-8")
            out["etc/xdg/huginn/qt.conf"] = (made / "qt.conf", 0o644)
        (made / "settings.ini").write_text("[Settings]\ngtk-theme-name=Huginn\ngtk-icon-theme-name=Huginn\ngtk-cursor-theme-name=Huginn\n"
                                           "gtk-application-prefer-dark-theme=true\ngtk-font-name=Inter Variable 10\n", encoding="utf-8")
        for v in ("3.0", "4.0"):
            out[f"etc/gtk-{v}/settings.ini"] = (made / "settings.ini", 0o644)
        pointers = theme / "pointers"                              # Huginn's pointers, each realm's, when make_pointers drew them
        for one in sorted(pointers.glob("Huginn*")) if (pointers / "Huginn/cursors/default").is_file() else []:
            where = f"usr/share/icons/{one.name}"
            for f in (one / "cursors").glob("*") if (one / "cursors/default").is_file() else []:
                if f.is_file() and not f.is_symlink():
                    out[f"{where}/cursors/{f.name}"] = (f, 0o644)
            if (one / "cursor.theme").is_file():
                out[f"{where}/cursor.theme"] = (one / "cursor.theme", 0o644)
            if one.name != "Huginn" and (one / "index.theme").is_file():   # (Huginn's own index is the icon theme's)
                out[f"{where}/index.theme"] = (one / "index.theme", 0o644)
    return out


def compositor_ready(kit: Path) -> tuple:
    """(the ready-built compositor in a tree, or None; why not). It must be for exactly the tree's compositor sources
    and be the bytes its note says."""
    kit = Path(kit)
    note, blob = read_pairs(kit / "prebuilt/huginn-compositor.for"), kit / "prebuilt/huginn-compositor.xz"
    if not blob.is_file() or not note:
        return None, "this update carries no ready-built compositor"
    if note.get("sources") != tree_hash(kit / "compositor", kit / "third_party/smithay"):
        return None, "the compositor's sources changed after its ready-built copy was made"
    try:
        binary = lzma.decompress(blob.read_bytes())
    except (lzma.LZMAError, OSError, EOFError):
        return None, "the ready-built compositor couldn't be unpacked"
    if hashlib.sha256(binary).hexdigest() != note.get("sha256") or binary[:4] != b"\x7fELF":
        return None, "the ready-built compositor isn't the one its note describes"
    return binary, ""


QT_PLUGINS = "usr/lib/x86_64-linux-gnu/qt6/plugins"
QT_QML = "usr/lib/x86_64-linux-gnu/qt6/qml/org/huginn/layershell"
# each part of Huginn's Qt look as built (qt/: the folder cmake built into) and where it goes
QT_PARTS = {"theme": ("libhuginntheme.so", f"{QT_PLUGINS}/platformthemes/libhuginntheme.so"),
            "style": ("libhuginnstyle.so", f"{QT_PLUGINS}/styles/libhuginnstyle.so"),
            "layershell": ("org/huginn/layershell/libhuginnlayershell.so", f"{QT_QML}/libhuginnlayershell.so"),
            "layershell-qmldir": ("org/huginn/layershell/qmldir", f"{QT_QML}/qmldir"),
            "layershell-types": ("org/huginn/layershell/huginnlayershell.qmltypes", f"{QT_QML}/huginnlayershell.qmltypes")}
QT_DEFAULT = "; Sunna OS: Qt apps' look until the shell writes each person's own (~/.config/huginn/qt.conf)\n[Look]\nscheme=dark\nicons=Huginn\nfont=Inter Variable,10\nfixed=JetBrains Mono,10\n\n[Menus]\ntop_bar=true\n\n"


KSTYLE = "var/lib/flatpak/extension/org.kde.KStyle.Huginn/x86_64/{branch}/styles/libhuginnstyle.so"


def kstyle_paths(qt: str) -> list:
    """Where the style goes for App Store Qt apps: an extension Flatpak doesn't manage (org.kde.KStyle.Huginn) for
    KDE's runtimes from the Qt it was built with on, as build.sh puts it (a plugin loads in a newer Qt, not an older)."""
    found = re.fullmatch(r"(\d+)\.(\d+)\.\d+", qt or "")
    if not found:
        return []
    major, minor = int(found.group(1)), int(found.group(2))
    return [KSTYLE.format(branch=f"{major}.{minor + i}") for i in range(3)]


def qt_version(root) -> str:
    """The Qt this system has ("6.10.2"), from dpkg's records, or ""."""
    try:
        status = (Path(root) / "var/lib/dpkg/status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for block in status.split("\n\n"):
        if re.search(r"^Package: libqt6core6(t64)?$", block, re.M) and re.search(r"^Status: install ok installed$", block, re.M):
            found = re.search(r"^Version: (?:\d+:)?(\d+\.\d+\.\d+)", block, re.M)
            if found:
                return found.group(1)
    return ""


def qt_ready(kit: Path, root) -> tuple:
    """({path on the system: bytes} of the ready-built Qt look in a tree for this system's Qt, or {}; why not)."""
    return qt_parts_for(kit, qt_version(root))


def qt_parts_for(kit: Path, have: str) -> tuple:
    """({path on the system: bytes}, why not): the ready-built Qt look in a tree for Qt `have` ("6.11.2"). The tree
    carries one for the Qt its image is built with (prebuilt/) and may carry others, one folder each
    (prebuilt/qt-6.11/: for systems that moved to a newer Ubuntu, huginn_release.py). It must be for exactly the tree's
    qt/ sources and for that Qt's major and minor version (the platform theme uses Qt's own inner interfaces), and be
    the bytes its note says."""
    kit = Path(kit)
    folders = [kit / "prebuilt"] + sorted((kit / "prebuilt").glob("qt-*"))
    notes = [(d, read_pairs(d / "huginn-qt.for")) for d in folders if (d / "huginn-qt.for").is_file()]
    if not notes:
        return {}, "this update carries no ready-built Qt look"
    mine = [(d, n) for d, n in notes if have and have.split(".")[:2] == n.get("qt", "").split(".")[:2]]
    if not mine:
        return {}, f"the ready-built Qt look is for Qt {' and '.join(n.get('qt', '?') for _d, n in notes)}, and this system has {have or 'no Qt'}"
    where, note = mine[0]
    if note.get("sources") != tree_hash(kit / "qt"):
        return {}, "the Qt look's sources changed after its ready-built copy was made"
    out = {}
    for part, (built, rel) in QT_PARTS.items():
        try:
            data = lzma.decompress((where / f"huginn-qt-{part}.xz").read_bytes())
        except (lzma.LZMAError, OSError, EOFError):
            return {}, "the ready-built Qt look couldn't be unpacked"
        program = built.endswith(".so")
        if hashlib.sha256(data).hexdigest() != note.get(f"{part}_sha256") or (data[:4] == b"\x7fELF") != program:
            return {}, "the ready-built Qt look isn't the one its note describes"
        out[rel] = data
    for rel in kstyle_paths(note.get("qt", "")):
        out[rel] = out[QT_PARTS["style"][1]]
    return out, ""


GTK_MODULE = "usr/lib/x86_64-linux-gnu/gtk-3.0/modules/libhuginn-menus.so"


def gtk_sources(kit) -> str:
    """One number for the GTK menu module's sources (gtk/'s C files)."""
    h = hashlib.sha256()
    for f in sorted((Path(kit) / "gtk").glob("*.[ch]")):
        h.update(f.name.encode() + b"\0" + sha256(f).encode() + b"\n")
    return h.hexdigest()


def gtk_ready(kit: Path, root) -> tuple:
    """({path on the system: bytes}, why not): Huginn's GTK menu module ready-built (gtk/menus.c), for exactly the
    tree's sources. GTK 3 keeps its interface for modules, so any GTK 3 loads it. (The session asks GTK apps to load it
    only when it's there: huginn-desktop-session.)"""
    kit, root = Path(kit), Path(root)
    out, why = {}, ""
    note = read_pairs(kit / "prebuilt/huginn-gtk.for")
    if not note:
        why = "this update carries no ready-built GTK menu module"
    elif note.get("sources") != gtk_sources(kit):
        why = "the GTK menu module's sources changed after its ready-built copy was made"
    else:
        try:
            data = lzma.decompress((kit / "prebuilt/huginn-gtk-menus.xz").read_bytes())
        except (lzma.LZMAError, OSError, EOFError):
            data = b""
        if data[:4] != b"\x7fELF" or hashlib.sha256(data).hexdigest() != note.get("sha256"):
            why = "the ready-built GTK menu module isn't the one its note describes"
        else:
            out[GTK_MODULE] = data
    return out, why


POINTERS = "usr/share/icons/Huginn"


def make_pointers(kit: Path, out: Path, runner=run) -> bool:
    """Huginn's pointers from the tree (pointers/make_pointers.py), every realm's, into `out`: Huginn/ (Aurora's),
    Huginn-Bifrost/ and the rest, and the plain ones (Huginn-Plain/…), each with cursors/ and cursor.theme; every name a file of its own, since what an
    update puts in place is files. False when they couldn't be made."""
    if not (Path(kit) / "pointers/make_pointers.py").is_file():
        return False
    code, _text = runner([sys.executable, str(Path(kit) / "pointers/make_pointers.py"), "--realms", str(out)], 600)
    return code == 0 and (Path(out) / "Huginn/cursors/default").is_file()


def plan(kit: Path, root, theme: Path = None) -> dict:
    """What applying a tree would do to the system under `root`, without doing it:
    {write: {path: (source, mode)}, remove: [paths], kept: [your changed settings files left alone], compositor: bytes|None, note}."""
    root = Path(root)
    want = {rel: f for rel, f in wanted_files(kit, theme).items() if rel not in LIVE_ONLY}
    try:
        old = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
        old = old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        old = {}
    write, kept = {}, []
    for rel, (src, mode) in sorted(want.items()):
        dest = _checked_path(root, rel)
        new_hash = sha256(src)
        if dest.is_file() and not dest.is_symlink():
            now = sha256(dest)
            if now == new_hash and (dest.stat().st_mode & 0o777) == mode:
                continue
            if rel.startswith(YOURS) and now != new_hash and now != old.get(rel):
                kept.append(rel)                                   # changed since Huginn OS put it there (or never recorded): yours
                continue
        elif dest.is_symlink() or dest.is_dir():
            continue                                               # (something else is there: not ours to replace)
        write[rel] = (src, mode)
    remove = []
    for module in sorted(forge_files(root, APP_DIR)):
        rel = f"{APP_DIR}/{module}"
        if rel not in want:
            remove.append(rel)
    for folder, endings in (("usr/share/huginn-shell", (".py",)), ("usr/share/huginn-shell/qml", (".qml", ".js")), ("usr/share/huginn-apps", (".py",)),
                            ("usr/share/huginn-apps/qml", (".qml", ".png")), ("usr/share/huginn-apps/help", (".md",))):
        here = root / folder
        for f in sorted(here.iterdir()) if here.is_dir() else []:
            if f.is_file() and f.name.endswith(endings) and f"{folder}/{f.name}" not in want:
                remove.append(f"{folder}/{f.name}")                # a module or a page this version no longer has
    for rel in LIVE_ONLY:                                          # put back by an earlier update: taken away again
        if (root / rel).is_file() and rel not in remove:
            remove.append(rel)
    looks = ("usr/share/color-schemes/", "usr/share/huginn-os/gtk/", "usr/lib/x86_64-linux-gnu/qt6/qml/org/huginn/tokens/", "usr/share/huginn-os/qt/")
    held = {rel: was for rel, was in old.items() if rel.startswith(looks)} if theme is None else {}       # the look couldn't be made: its files stay
    for rel, was in old.items():                                   # a system file this version no longer ships, still as it was put
        if rel not in want and rel not in held and rel.startswith("usr/") and rel not in remove and _checked_path(root, rel).is_file() and sha256(root / rel) == was:
            remove.append(rel)
    binary, note = compositor_ready(kit)
    here = root / "usr/bin/huginn-compositor"
    if binary is not None and here.is_file() and hashlib.sha256(binary).hexdigest() == sha256(here):
        binary = None                                              # (already this one)
    qt, qt_note = qt_ready(kit, root)
    qt = {rel: data for rel, data in qt.items() if not ((root / rel).is_file() and hashlib.sha256(data).hexdigest() == sha256(root / rel))}
    gtk, gtk_note = gtk_ready(kit, root)
    gtk = {rel: data for rel, data in gtk.items() if not ((root / rel).is_file() and hashlib.sha256(data).hexdigest() == sha256(root / rel))}
    return {"kit": Path(kit), "write": write, "remove": remove, "kept": kept, "compositor": binary, "note": note, "qt": qt, "qt_note": qt_note,
            "gtk": gtk, "gtk_note": gtk_note, "want": want, "held": held}


# ------------------------------------------------------------------------------------------------ putting it in place
def _put(src, dest: Path, mode: int) -> None:
    if isinstance(src, bytes):
        _store().write_bytes(dest, src, mode=mode)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f".{dest.name}.huginn-part")
    shutil.copyfile(src, part)
    os.chmod(part, mode)
    os.replace(part, dest)                                         # (a running program keeps the file it has open)


def apply_plan(p: dict, root, keep: Path) -> dict:
    """Do what plan() worked out, keeping every file it replaces or removes in `keep` (a folder) with a list of what
    it made new, so undo() can put the system back exactly. Returns {written, removed, made}."""
    root, keep = Path(root), Path(keep)
    if keep.exists():
        shutil.rmtree(keep)
    (keep / "files").mkdir(parents=True)
    made, touched = [], []
    work = dict(p["write"])
    if p.get("compositor") is not None:
        work["usr/bin/huginn-compositor"] = (p["compositor"], 0o755)
    for rel, data in list((p.get("qt") or {}).items()) + list((p.get("gtk") or {}).items()):
        work[rel] = (data, 0o644)
    for rel in list(work) + list(p["remove"]):
        dest = _checked_path(root, rel)
        if dest.is_file():
            (keep / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, keep / "files" / rel)
            touched.append(rel)
        else:
            made.append(rel)
    for extra in (SOURCE, MANIFEST):
        if (root / extra).is_file() and extra not in touched:
            (keep / "files" / extra).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / extra, keep / "files" / extra)
            touched.append(extra)
        elif extra not in touched:
            made.append(extra)
    _put(json.dumps({"made": made, "touched": touched}).encode(), keep / "undo.json", 0o644)
    for rel, (src, mode) in work.items():
        if rel.startswith(FORGE_DESTINATIONS):
            # Recheck the staged source and use the store's exclusive temporary file.
            src = _checked_path(p["kit"], str(src.relative_to(p["kit"]))).read_bytes()
        _put(src, _checked_path(root, rel), mode)
    for rel in p["remove"]:
        try:
            _checked_path(root, rel).unlink()
        except OSError:
            pass
    manifest = dict(p.get("held") or {})
    manifest.update({rel: sha256(root / rel) for rel in p["want"] if _checked_path(root, rel).is_file() and rel not in p["kept"]})
    _put(json.dumps(manifest, indent=0, sort_keys=True).encode(), root / MANIFEST, 0o644)
    return {"written": sorted(work), "removed": list(p["remove"]), "made": made}


def undo(root, keep: Path) -> int:
    """Put back what apply_plan() kept. Returns how many files it restored or took away."""
    root, keep = Path(root), Path(keep)
    try:
        note = json.loads((keep / "undo.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise Problem("There's no earlier version kept to go back to.") from err
    n = 0
    for rel in note.get("touched", []):
        src = _checked_path(keep / "files", rel)
        if src.is_file():
            data = src.read_bytes() if rel.startswith(FORGE_DESTINATIONS) else src
            _put(data, _checked_path(root, rel), src.stat().st_mode & 0o777)
            n += 1
    for rel in note.get("made", []):
        if _checked_path(root, rel).is_file():
            (root / rel).unlink()
            n += 1
    return n


def after(root, written: list, removed: list, kit: Path = None, runner=run, real: bool = None) -> list:
    """What a real system needs told after its files changed (only on the real root, unless `real` says). Returns
    what didn't work."""
    if not (str(root) == "/" if real is None else real):
        return []
    changed, failed = set(written) | set(removed), []

    def any_under(*prefixes) -> bool:
        return any(c.startswith(prefixes) for c in changed)

    def do(argv, timeout=900, must=False):
        code, text = runner(argv, timeout)
        if code != 0 and (must or code not in (127,)):
            failed.append(f"{' '.join(argv[:3])}: {text.strip().splitlines()[-1][:160] if text.strip() else code}")
    do([sys.executable, "-m", "compileall", "-q", "/usr/share/huginn-apps", "/usr/share/huginn-shell"], 900)
    if any_under("etc/systemd/", "usr/lib/systemd/"):
        do(["systemctl", "daemon-reload"], 120)
    if kit is not None:                                            # the image's own steps that are safe to do again on a running system
        for hook in sorted((Path(kit) / "config/hooks").glob("*.sh")):
            if re.search(r"^# On update: run\b", hook.read_text(encoding="utf-8", errors="replace"), re.M):
                do(["sh", str(hook)], 600)
    if any_under("etc/udev/"):
        do(["udevadm", "control", "--reload"], 60)
    if any_under("usr/share/polkit-1/", "etc/polkit-1/"):
        pass                                                       # (polkit watches its folders)
    if any_under("usr/share/applications/"):
        do(["update-desktop-database", "-q", "/usr/share/applications"], 120)
    if any_under("usr/share/icons/"):
        for theme in ("hicolor", "Huginn"):
            do(["gtk-update-icon-cache", "-q", "-t", "-f", f"/usr/share/icons/{theme}"], 300)
    if any_under("usr/share/initramfs-tools/", "usr/share/plymouth/", "etc/modules-load.d/"):
        do(["update-initramfs", "-u"], 1200)
    if any_under("etc/grub.d/", "etc/default/grub"):
        do(["update-grub"], 600)
    return failed


def stamp_release(root, date: str) -> None:
    """BUILD_ID in /etc/os-release follows the version in place: in the file itself (Ubuntu's /etc/os-release is a
    link to /usr/lib/os-release, and stays one), its mode as it was (going back left it 0644 whatever it had been)."""
    path = Path(root) / "etc/os-release"
    try:
        if path.is_symlink():
            real = path.resolve()
            if Path(root).resolve() not in real.parents:              # (a link out of the system: left alone)
                return
            path = real
        text = path.read_text(encoding="utf-8")
        mode = path.stat().st_mode & 0o777
    except OSError:
        return
    new = re.sub(r"^BUILD_ID=.*$", "BUILD_ID=" + date.replace("-", ""), text, flags=re.M)
    if new != text:
        _put(new.encode(), path, mode)


# ------------------------------------------------------------------------------------------------ the three steps
def stage(root, get=fetch, runner=run, sha: str = "", log=print, force: bool = False) -> dict:
    """Fetch and check the newest version and get its packages; leave it ready for apply(). Returns the state's
    "staged" ({sha, date, title, news, kit}) or {} when this system is already the newest (or the newest is the one
    it went back from, and this wasn't asked for by a person: `force`)."""
    root = Path(root)
    if is_live(root):
        raise Problem("This is Sunna OS running from the installation drive: it is as new as the drive. Install it, and the installed system keeps itself up to date.")
    have = source(root)
    st = load_state(root)
    staged = st.get("staged")
    if isinstance(staged, dict) and staged.get("sha") == have["commit"]:
        finish_apply(root, st)
    elif st.get("applying"):
        raise Problem("Finish the interrupted Sunna OS update in Software Update before fetching another.")
    found = look(root, get)
    new = found["latest"]
    if sha and sha != new["sha"]:
        raise Problem("A newer version arrived while this one was being looked at: look again.")
    if not found["waiting"] or (found["skipped"] and not force):
        save_state(root, checked=int(time.time()), problem=not_moved(load_state(root)))
        return {}
    st = load_state(root)
    if isinstance(st.get("staged"), dict) and st["staged"].get("sha") == new["sha"] and Path(st["staged"].get("kit", "/nonexistent")).is_dir():
        return st["staged"]
    log(f"Fetching Sunna OS {new['date']} ({new['sha'][:7]})…")
    data = get(f"https://codeload.github.com/{have['repo']}/tar.gz/{new['sha']}", 900, MAX_TREE)
    hold = state_dir(root) / "staged"
    if hold.exists():
        shutil.rmtree(hold)
    kit = hold / new["sha"][:12]
    unpack(data, kit)
    bad = check_kit(kit)
    if bad:
        shutil.rmtree(hold, ignore_errors=True)
        raise Problem("That version of Sunna OS isn't sound, so it wasn't taken: " + "; ".join(bad[:3]) + ".")
    need = missing_packages(kit, runner) if str(root) == "/" else []
    if need:
        try:
            install_packages(kit, need, runner, log)
        except Problem:
            shutil.rmtree(hold, ignore_errors=True)
            raise
    if str(root) == "/" and not is_live(root):
        # the installation drive's own packages, put in by an older update: taken away again, as the installer does
        code, out = runner(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n"] + list(LIVE_ONLY_PACKAGES), 60)
        there = [line.split()[0] for line in out.splitlines() if line.endswith(" installed")]
        if there:
            log(f"Taking away what only the installation drive needs: {', '.join(there)}")
            runner(["apt-get", "purge", "-y"] + there, 900, {"DEBIAN_FRONTEND": "noninteractive"})
    staged = {"sha": new["sha"], "date": new["date"], "title": new["title"], "news": found["news"], "kit": str(kit), "packages": need}
    save_state(root, staged=staged, checked=int(time.time()), problem="")
    return staged


def finish_apply(root, st: dict) -> dict:
    """Finish recording an installed commit, without changing the installed files or taking another backup."""
    folder = state_dir(root)
    result = st.get("completed")
    changes = {}
    if result:
        pending, previous = folder / "applying", folder / "previous"
        if pending.is_dir():
            if previous.exists():
                shutil.rmtree(previous)
            pending.rename(previous)
        changes = {"applied": result, "previous": st["before_apply"], "skip": ""}
    save_state(root, staged=None, applying=None, completed=None, before_apply=None, problem=(result or {}).get("refused", ""), **changes)
    mark_ready(root, False)
    shutil.rmtree(folder / "staged", ignore_errors=True)
    return result or {}


def apply(root, runner=run, log=print) -> dict:
    """Put the staged version in place. Returns {sha, date, written, removed, kept, compositor, failed}."""
    root = Path(root)
    st = load_state(root)
    staged = st.get("staged") if isinstance(st.get("staged"), dict) else None
    have = source(root)
    if staged and staged["sha"] == have["commit"]:
        return finish_apply(root, st)
    if not staged or not Path(staged.get("kit", "/nonexistent")).is_dir():
        raise Problem("No update is waiting to be put in place.")
    kit = Path(staged["kit"])
    bad = check_kit(kit)
    if bad:
        raise Problem("The waiting update isn't sound any more (" + bad[0] + "). Look for updates again.")
    pending = state_dir(root) / "applying"
    if (pending / "undo.json").is_file():
        undo(root, pending)
    save_state(root, applying=staged["sha"], completed=None, before_apply={"commit": have["commit"], "date": have["date"]},
               problem="Sunna OS didn't finish updating. Try Again in Software Update.")
    with tempfile.TemporaryDirectory(prefix="huginn-theme-") as tmp:
        theme = Path(tmp) / "theme"
        if not make_theme(kit, root, theme, runner):
            theme = None
            log("The look's files couldn't be made from this version's tokens: the look stays as it is.")
        elif not make_pointers(kit, theme / "pointers", runner):
            log("Sunna's pointers couldn't be drawn from this version: the pointers stay as they are.")
        p = plan(kit, root, theme)
        done = apply_plan(p, root, pending)
    branch, refused = keep_origin(have, channel(kit))
    if refused:
        log(refused)
    failed = after(root, done["written"], done["removed"], kit, runner)
    result = {"sha": staged["sha"], "date": staged["date"], "written": len(done["written"]), "removed": len(done["removed"]), "kept": p["kept"],
              "compositor": "replaced" if p["compositor"] is not None else (p["note"] or "already this version's"),
              "qt": "replaced" if p.get("qt") else (p.get("qt_note") or "already this version's"),
              "gtk": "replaced" if p.get("gtk") else (p.get("gtk_note") or "already this version's"), "failed": failed, "from": have["commit"], "when": int(time.time()), "refused": refused}
    save_state(root, completed=result)
    stamp_release(root, staged["date"])
    write_source(root, have["repo"], branch, staged["sha"], staged["date"])
    return finish_apply(root, load_state(root))


def back(root, runner=run) -> dict:
    """Go back to the version before the last update (once: the one before that isn't kept)."""
    root = Path(root)
    st = load_state(root)
    if st.get("applying"):
        raise Problem("Finish the interrupted update before going back to an earlier version.")
    was = source(root)
    n = undo(root, state_dir(root) / "previous")
    shutil.rmtree(state_dir(root) / "previous", ignore_errors=True)
    now = source(root)
    stamp_release(root, now["date"])
    after(root, ["usr/share/huginn-apps/x", "usr/share/applications/x", "etc/systemd/x"], [], None, runner)
    save_state(root, staged=None, previous=None, skip=was["commit"], applied=dict(st.get("applied") or {}, undone=True), problem="")   # (not taken again on its own)
    (state_dir(root) / "ready").unlink(missing_ok=True)
    return {"files": n, "commit": now["commit"], "date": now["date"]}


def mark_ready(root, on: bool = True) -> None:
    """The mark the start-up service looks for: a staged update is put in place before the sign-in screen."""
    path = state_dir(root) / "ready"
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def record(kit, root, commit: str = "", date: str = "", theme: Path = None) -> int:
    """For the image's build: note which version this system is and what each of its own files was when it was put
    there, so a later update can tell your changes from its own. Returns how many files it noted. Where it gets its
    updates comes from the tree being built only when the system doesn't say yet; after that it is kept, as in apply()."""
    kit, root = Path(kit), Path(root)
    have, asked = source(root), channel(kit)
    if have["repo"] and have["branch"]:
        have["branch"], refused = keep_origin(have, asked)
        if refused:
            print(refused, file=sys.stderr)
    else:
        have = {"repo": repo_of(asked["repo"]), "branch": asked["branch"] if re.fullmatch(r"[\w./-]{1,100}", asked["branch"]) else ""}
    if have["repo"] and have["branch"]:
        write_source(root, have["repo"], have["branch"], commit if re.fullmatch(r"[0-9a-f]{40}", commit or "") else "", date[:10])
    want = wanted_files(kit, theme)
    manifest = {rel: sha256(root / rel) for rel in want if _checked_path(root, rel).is_file() and not (root / rel).is_symlink()}
    _put(json.dumps(manifest, indent=0, sort_keys=True).encode(), root / MANIFEST, 0o644)
    return len(manifest)


def make_prebuilt(kit, binary) -> dict:
    """For whoever builds the image: put a built compositor in the tree (prebuilt/), noted as being for exactly the
    tree's compositor sources, so systems updating to this tree get it."""
    kit, data = Path(kit), Path(binary).read_bytes()
    if data[:4] != b"\x7fELF":
        raise Problem("That isn't a program.")
    out = kit / "prebuilt"
    out.mkdir(exist_ok=True)
    note = {"sources": tree_hash(kit / "compositor", kit / "third_party/smithay"), "sha256": hashlib.sha256(data).hexdigest()}
    old = read_pairs(out / "huginn-compositor.for")
    if old.get("sources") != note["sources"] or old.get("sha256") != note["sha256"] or not (out / "huginn-compositor.xz").is_file():
        (out / "huginn-compositor.xz").write_bytes(lzma.compress(data, preset=6))
        (out / "huginn-compositor.for").write_text(f"# The compositor, built for exactly these sources (compositor/ and third_party/smithay/).\nsources: {note['sources']}\nsha256: {note['sha256']}\n", encoding="utf-8")
        note["written"] = True
    return note


def make_prebuilt_qt(kit, built, qt: str, extra: bool = False) -> dict:
    """The same for Huginn's Qt parts (qt/): the platform theme, the style and the shell's layer-shell module, from the
    folder cmake built them into, noted as being for exactly the tree's qt/ sources and for the Qt they were built
    with (systems with another major or minor Qt version keep theirs). `extra`: for another Ubuntu release's Qt than
    the image's, in a folder of its own (prebuilt/qt-6.11/), which systems moving to that release need."""
    kit, built, out = Path(kit), Path(built), Path(kit) / "prebuilt"
    if extra:
        found = re.fullmatch(r"(\d+)\.(\d+)\.\d+", qt or "")
        if not found:
            raise Problem("That isn't a Qt version (6.11.2, say).")
        out = out / f"qt-{found.group(1)}.{found.group(2)}"
    if not re.fullmatch(r"\d+\.\d+\.\d+", qt or ""):
        raise Problem("That isn't a Qt version (6.10.2, say).")
    parts = {}
    for part, (name, _rel) in QT_PARTS.items():
        try:
            parts[part] = (built / name).read_bytes()
        except OSError:
            raise Problem(f"{name} isn't in {built}: build qt/ there first.") from None
        if (parts[part][:4] == b"\x7fELF") != name.endswith(".so"):
            raise Problem(f"{name} in {built} isn't what it should be.")
    out.mkdir(exist_ok=True)
    note = {"sources": tree_hash(kit / "qt"), "qt": qt}
    note.update({f"{k}_sha256": hashlib.sha256(v).hexdigest() for k, v in parts.items()})
    if read_pairs(out / "huginn-qt.for") != note or not all((out / f"huginn-qt-{k}.xz").is_file() for k in parts):
        for k, v in parts.items():
            (out / f"huginn-qt-{k}.xz").write_bytes(lzma.compress(v, preset=6))
        (out / "huginn-qt.for").write_text("# Sunna's Qt parts (qt/), built for exactly these sources and this Qt.\n"
                                           + "".join(f"{k}: {v}\n" for k, v in note.items()), encoding="utf-8")
        note["written"] = True
    return note


def make_prebuilt_gtk(kit, built) -> dict:
    """The same for the GTK menu module (gtk/), from the library gtk/build.sh made, noted as being for exactly the
    tree's gtk/ sources."""
    kit, out = Path(kit), Path(kit) / "prebuilt"
    try:
        data = Path(built).read_bytes()
    except OSError:
        raise Problem(f"{built} isn't there: build gtk/ first (gtk/build.sh).") from None
    if data[:4] != b"\x7fELF":
        raise Problem(f"{built} isn't a built library.")
    note = {"sources": gtk_sources(kit), "sha256": hashlib.sha256(data).hexdigest()}
    try:
        same = lzma.decompress((out / "huginn-gtk-menus.xz").read_bytes()) == data
    except (lzma.LZMAError, OSError, EOFError):
        same = False
    if read_pairs(out / "huginn-gtk.for") != note or not same:
        out.mkdir(exist_ok=True)
        (out / "huginn-gtk-menus.xz").write_bytes(lzma.compress(data, preset=6))
        (out / "huginn-gtk.for").write_text("# Sunna's GTK menu module (gtk/), built for exactly these sources.\n"
                                            + "".join(f"{k}: {v}\n" for k, v in note.items()), encoding="utf-8")
        note["written"] = True
    return note


# ------------------------------------------------------------------------------------------------ the command
def main(argv: list) -> int:
    what = argv[0] if argv else "look"
    root = Path(os.environ.get("HUGINN_OSUPDATE_ROOT") or "/")
    if (what not in ("stage", "auto", "apply", "apply-at-start", "back")
            or (os.geteuid() != 0 and root == Path("/")) or os.environ.get("HUGINN_OSUPDATE_HANDED") == "1"):
        return run_command(argv, what, root)
    try:
        folder = state_dir(root)
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "operation.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return run_command(argv, what, root, lock.fileno())
    except BlockingIOError:
        print("Sunna OS Software Update is already running.", file=sys.stderr)
    except OSError as why:
        print(f"Couldn't lock Sunna OS Software Update: {why}", file=sys.stderr)
    return 1


def run_command(argv: list, what: str, root: Path, lock_fd: int = None) -> int:
    say = lambda obj: print(json.dumps(obj))                       # noqa: E731
    try:
        # the build's own verbs write into a folder the caller names: run by the build (as root) or by hand on a kit, never
        # through pkexec, whose rule names this program but not its arguments (A3-L12)
        if os.environ.get("PKEXEC_UID") and (what in ("record", "prebuilt", "prebuilt-gtk") or what.startswith("prebuilt-qt")):
            print("That's for building an image, not for Software Update.", file=sys.stderr)
            return 77
        if what == "record" and len(argv) >= 3:                    # build.sh: record <tree> <root> [commit] [date] [theme folder]
            print(record(argv[1], argv[2], argv[3] if len(argv) > 3 else "", argv[4] if len(argv) > 4 else "", Path(argv[5]) if len(argv) > 5 else None))
            return 0
        if what == "prebuilt" and len(argv) >= 3:                  # prebuilt <tree> <built compositor>
            print(json.dumps(make_prebuilt(argv[1], argv[2])))
            return 0
        if what == "prebuilt-qt" and len(argv) >= 4:               # prebuilt-qt <tree> <folder qt/ was built in> <Qt version>
            print(json.dumps(make_prebuilt_qt(argv[1], argv[2], argv[3])))
            return 0
        if what == "prebuilt-qt-extra" and len(argv) >= 4:         # the same, built on a newer Ubuntu (huginn_release.py)
            print(json.dumps(make_prebuilt_qt(argv[1], argv[2], argv[3], extra=True)))
            return 0
        if what.startswith("ubuntu-") or what == "move-at-start":  # moving to the next Ubuntu release
            import huginn_release
            return huginn_release.main(argv)
        if what == "prebuilt-gtk" and len(argv) >= 3:              # prebuilt-gtk <tree> <built libhuginn-menus.so>
            print(json.dumps(make_prebuilt_gtk(argv[1], argv[2])))
            return 0
        if what == "look":                                         # anyone may ask
            say(look(root))
            return 0
        if what == "state":
            say({"state": load_state(root), "have": source(root), "auto": auto_wanted(root), "canGoBack": (state_dir(root) / "previous/undo.json").is_file()})
            return 0
        if os.geteuid() != 0 and str(root) == "/":
            print("This needs to be run as the administrator (Software Update asks for you).", file=sys.stderr)
            return 77
        if what in ("stage", "auto"):
            try:                                                   # (a local repair: no network, whatever the setting)
                import huginn_release
                if huginn_release.live_sources(root):
                    print("Ubuntu's software sources now point at the live archive (they named the build's snapshot).")
                if drop_live_leftovers(root):
                    print("The installation drive's sign-in, left on this system, is taken away.")
            except Exception as why:                               # noqa: BLE001  (never in the way of the rest)
                print(f"The software sources weren't checked: {why}", file=sys.stderr)
            if what == "auto" and not auto_wanted(root):
                return 0
            staged = stage(root, log=lambda t: print(t, flush=True), force=what == "stage")
            if staged:
                if what == "stage" or not load_state(root).get("problem"):
                    mark_ready(root)
                    print(f"Ready: Sunna OS {staged['date']} ({staged['sha'][:7]}) goes in at the next start-up.")
            else:
                print("Sunna OS is up to date.")
            if what == "auto":                                     # and a new Ubuntu, fetched but never put in by itself
                import huginn_release
                try:
                    said = huginn_release.auto(root)
                    if said:
                        print(said)
                except huginn_release.Problem as why:              # (its Problem: this file may be running as __main__, apart from the module it imports)
                    huginn_release.save(root, problem=str(why), checked=int(time.time()))
                    print(f"The next Ubuntu: {why}", file=sys.stderr)
            return 0
        if what in ("apply", "apply-at-start"):
            st = load_state(root)
            staged = st.get("staged")
            if isinstance(staged, dict) and staged.get("sha") == source(root)["commit"]:
                finish_apply(root, st)
                print("Sunna OS is up to date.")
                return 0
            if what == "apply-at-start":
                if st.get("applying") or not isinstance(staged, dict):
                    mark_ready(root, False)
                    return 0
                if not (state_dir(root) / "ready").is_file():
                    return 0
            kit = Path(staged.get("kit", "")) if isinstance(staged, dict) else None
            mine = Path(__file__).resolve()
            newer = kit / "apps/huginn_osupdate.py" if kit else None
            if newer is not None and newer.is_file() and newer.resolve() != mine and os.environ.get("HUGINN_OSUPDATE_HANDED") != "1":
                # the version being installed knows best how it is installed: hand over to its own copy of this
                before = source(root)
                code = subprocess.call([sys.executable, str(newer), what], env={**os.environ, "HUGINN_OSUPDATE_HANDED": "1"},
                                       pass_fds=(lock_fd,) if lock_fd is not None else ())
                refused = hold_origin(root, before)                # (where updates come from is this copy's to say, not the new one's)
                if refused:
                    print(refused)
                return code
            done = apply(root, log=lambda t: print(t, flush=True))
            print(f"Sunna OS is now {done['date']} ({done['sha'][:7]}): {done['written']} file{'' if done['written'] == 1 else 's'} put in place, {done['removed']} taken away."
                  + (f" Left alone because you changed them: {', '.join(done['kept'][:6])}." if done["kept"] else "")
                  + ("" if done["compositor"] == "replaced" else f" The compositor: {done['compositor']}.")
                  + ("" if done.get("qt", "replaced") in ("replaced", "already this version's") else f" Qt apps' look: {done['qt']}.")
                  + ("" if done.get("gtk", "replaced") in ("replaced", "already this version's") else f" Old GTK apps' menus: {done['gtk']}.")
                  + (f" Not everything afterwards worked: {'; '.join(done['failed'][:3])}." if done["failed"] else "")
                  + (f" {done['refused']}" if done.get("refused") else ""))
            return 0
        if what == "back":
            done = back(root)
            print(f"Sunna OS went back to {done['date'] or 'the version before'} ({done['commit'][:7] or 'as installed'}).")
            return 0
        if what in ("auto-on", "auto-off"):
            import huginn_release
            huginn_release.set_conf(root, "auto", "yes" if what == "auto-on" else "no")
            return 0
        print("huginn-os-update: look | state | stage | apply | back | auto | auto-on | auto-off | ubuntu-… (huginn_release.py)", file=sys.stderr)
        return 64
    except Exception as err:                                       # noqa: BLE001
        # anything at all: said, kept for Software Update to show, and (at start-up) not tried again at every start
        why = str(err) if isinstance(err, Problem) else f"Something went wrong putting it in place ({type(err).__name__}: {str(err)[:160]})."
        try:
            if what in ("stage", "auto", "apply", "apply-at-start") and (os.geteuid() == 0 or str(root) != "/"):
                save_state(root, problem=why, checked=int(time.time()))
                if what in ("apply", "apply-at-start"):
                    mark_ready(root, False)                        # (a start-up never tries the same broken update twice)
                if not isinstance(err, Problem):
                    import traceback
                    (state_dir(root) / "last-error.txt").write_text(f"huginn-os-update {what}\n" + traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        print(why, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
