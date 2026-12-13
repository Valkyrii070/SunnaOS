#!/usr/bin/env python3
"""Huginn OS moves to each new Ubuntu: the Ubuntu under Huginn OS goes from one release to the next in place
(26.04 → 26.10 → 27.04 …), and your files, apps, settings and Huginn OS itself stay. No new installation.

Which releases. /usr/share/huginn-os/ubuntu-releases, which comes with Huginn OS's own updates, lists the Ubuntu
releases this version of Huginn OS is made and checked for, oldest first. A release goes in that list only once Huginn
OS has been checked on it, so a computer is never moved to an Ubuntu its desktop hasn't been tried on. How far a
computer follows (`ubuntu:` in /etc/huginn/os-update.conf; Settings › Software Update):

    every    each new release, every six months: the newest drivers, Mesa and kernel (the default)
    lts      long-term releases only, every two years
    stay     never moves

Releases are taken one at a time and in order (Ubuntu supports no other way), except that `lts` goes from one
long-term release straight to the next, as Ubuntu does. A release past its nine months is fetched from Ubuntu's
old-releases archive on the way through.

The move, in the same steps as Huginn OS's own updates:

    stage    in the background, nothing of the running system changed: the new release's package lists in a folder of
             their own, the whole move worked out by apt itself and checked (nothing Huginn OS needs is taken away,
             every package Huginn OS lists is there, the compositor's libraries are still there, Huginn's Qt parts
             are built for the new release's Qt, there's room), every package fetched, and the newest Huginn OS with
             them. Other software sources (a PPA, Steam's) are left out of all of it: their packages are for the old
             release.
    move     when a person chooses (Software Update's Move When I Restart), at the next start, on its own before
             anything else starts (systemd's offline updates: system-update.target), with the start-up picture
             saying how far along: a restore point first ("Before Ubuntu 26.10"), the other sources turned off, the
             sources switched, apt's full upgrade from what was fetched, Huginn OS's own files put in place again on
             top, then a restart into the new release.
    back     if the move fails part-way, apt is given one go at mending it; if that fails too, the restore point is
             made the system again and the computer restarts as it was (the half-moved one is kept aside until
             Software Update tidies it). Afterwards, "Before Ubuntu 26.10" stays among the restore points (here and
             in the start-up menu) until you remove it.

Run as root through /usr/libexec/huginn-os-update (huginn_osupdate.py hands these words over). Every function takes
the root folder it works on, and commands are run by a `runner` that runs them in that system, so the tests use a
made-up system and the real check (scripts/tests/ubuntu_move_check.sh) a copy of the built image in a chroot.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import huginn_osupdate as osu                                       # noqa: E402

Problem = osu.Problem
STAGE = "var/lib/huginn-os-update/release"                         # what a move needs, fetched (and the /system-update link points here)
STATE = "var/lib/huginn-os-update/release.json"                    # what Software Update shows (anyone may read it)
RELEASES = "usr/share/huginn-os/ubuntu-releases"
TREE_RELEASES = "config/overlay/" + RELEASES
CONF = "etc/huginn/os-update.conf"
SOURCES = "etc/apt/sources.list.d"
UPDATE_LINK = "system-update"                                      # systemd starts system-update.target while it exists
PK_PREPARED = "var/lib/PackageKit/prepared-update"
TRACKS = ("every", "lts", "stay")
UBUNTU_HOSTS = re.compile(r"^https?://([a-z0-9.-]*\.)?(archive|security|old-releases|ports)\.ubuntu\.com(/|$)|^(https?|file|ftp)://[^ ]*/ubuntu(-ports)?/?$", re.I)
OLD_RELEASES = "https://old-releases.ubuntu.com/ubuntu"
ARCHIVE = "https://archive.ubuntu.com/ubuntu"
SECURITY = "https://security.ubuntu.com/ubuntu"
POCKETS = ("-updates", "-security", "-backports", "-proposed")
# never taken away by a move, whatever Huginn OS's lists say: without them the computer doesn't start or can't be mended
PROTECTED = {"apt", "dpkg", "systemd", "systemd-sysv", "udev", "linux-generic", "shim-signed", "grub-efi-amd64-signed", "grub-common", "grub2-common",
             "btrfs-progs", "cryptsetup", "cryptsetup-initramfs", "initramfs-tools", "python3", "python3-pyside6.qtcore", "network-manager", "sudo", "polkitd", "plymouth"}
ROOM = 2 << 30                                                     # left free after the packages are in, besides what apt says it needs
APT_KEEP = ["-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold", "-o", "APT::Get::Always-Include-Phased-Updates=true",
            "-o", "APT::Install-Recommends=false", "-o", "Dpkg::Use-Pty=0"]
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none", "NEEDRESTART_MODE": "l", "UCF_FORCE_CONFFOLD": "1"}


def is_ubuntu(uri: str) -> bool:
    """An address of Ubuntu's archive or a mirror of it (…/ubuntu), not a PPA."""
    return bool(UBUNTU_HOSTS.match(uri or "")) and "launchpad" not in uri.lower()


def sys_path(rel: str) -> str:
    """A path as the system itself (and so every command run in it) sees it."""
    return "/" + rel.lstrip("/")


# ------------------------------------------------------------------------------------------------ which release
def read_releases(path: Path) -> list:
    """[{name, version, lts}], oldest first, from a list like /usr/share/huginn-os/ubuntu-releases."""
    out = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if len(words) >= 2 and re.fullmatch(r"[a-z]{3,20}", words[0]) and re.fullmatch(r"\d\d\.\d\d", words[1]):
            out.append({"name": words[0], "version": words[1], "lts": "lts" in words[2:]})
    return out


def conf(root) -> dict:
    return osu.read_pairs(Path(root) / CONF)


def set_conf(root, key: str, value: str) -> None:
    """One setting in /etc/huginn/os-update.conf, the others left as they are."""
    path = Path(root) / CONF
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    lines = [ln for ln in lines if ln.partition(":")[0].strip() != key] + [f"{key}: {value}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    osu._put(("\n".join(lines) + "\n").encode(), path, 0o644)


def track(root) -> str:
    got = conf(root).get("ubuntu", "every").lower()
    return got if got in TRACKS else "every"


def _words(line: str) -> tuple:
    """A one-line source ("deb [opts…] URI suite components…"): (type, URI, suite, the index of the URI) or ()."""
    words = line.split("#", 1)[0].split()
    if not words or words[0] not in ("deb", "deb-src"):
        return ()
    i = 1
    if i < len(words) and words[i].startswith("["):
        while i < len(words) and not words[i].endswith("]"):
            i += 1
        i += 1
    return (words[0], words[i], words[i + 1], i) if len(words) > i + 1 else ()


def _base(suite: str) -> str:
    for p in POCKETS:
        if suite.endswith(p):
            return suite[:-len(p)]
    return suite


def stanzas(text: str) -> list:
    """deb822 sources (one dict of field → value per paragraph; comments dropped)."""
    out, cur = [], {}
    for line in text.splitlines() + [""]:
        if not line.strip():
            if cur:
                out.append(cur)
            cur = {}
            continue
        if line.lstrip().startswith("#"):
            continue
        if line[:1] in (" ", "\t") and cur:
            last = list(cur)[-1]
            cur[last] += "\n" + line.strip()
            continue
        k, sep, v = line.partition(":")
        if sep:
            cur[k.strip().lower()] = v.strip()
    return out


def ubuntu_sources(root) -> dict:
    """The system's Ubuntu sources: {file (relative), kind: deb822|list, release, uris: [...]}. A Problem when there
    are none, or they don't agree on one release."""
    root = Path(root)
    found = []
    deb822 = root / SOURCES / "ubuntu.sources"
    if deb822.is_file():
        for s in stanzas(deb822.read_text(encoding="utf-8", errors="replace")):
            if s.get("enabled", "yes").lower() == "no":
                continue
            uris = s.get("uris", "").split()
            if any(is_ubuntu(u) for u in uris):
                found += [(_base(x), uris) for x in s.get("suites", "").split()]
        if found:
            kind, rel = "deb822", f"{SOURCES}/ubuntu.sources"
    if not found:
        legacy = root / "etc/apt/sources.list"
        for line in (legacy.read_text(encoding="utf-8", errors="replace").splitlines() if legacy.is_file() else []):
            got = _words(line)
            if got and got[0] == "deb" and is_ubuntu(got[1]):
                found.append((_base(got[2]), [got[1]]))
        kind, rel = "list", "etc/apt/sources.list"
    names = sorted({n for n, _u in found})
    if not names:
        raise Problem("This computer's software sources don't name an Ubuntu release, so it can't be moved to the next one.")
    if len(names) > 1:
        raise Problem(f"This computer's software sources name more than one Ubuntu release ({', '.join(names)}): put them in order first.")
    return {"file": rel, "kind": kind, "release": names[0], "uris": sorted({u for _n, us in found for u in us})}


SNAPSHOT_HOST = "snapshot.ubuntu.com"
LOOSE = re.compile(r'^\s*Acquire::Check-Valid-Until\s+"?false"?\s*;\s*$', re.M | re.I)


def live_sources(root) -> bool:
    """Point an installed system at Ubuntu's live archive. The image is built from one dated snapshot of the archive
    (snapshot.ubuntu.com/…/<date>) with the check that refuses stale package lists turned off, so that two builds
    of a commit match; left like that, the computer would never get an Ubuntu security fix published after that
    date, and would take old lists replayed to it for ever. This writes the usual two sources (the archive with
    -updates, and the security archive) and turns the check back on. Run by the build's cleanup, the installer and
    the updater's regular look. True when something changed."""
    root = Path(root)
    changed = False
    f = root / SOURCES / "ubuntu.sources"
    if f.is_file():
        text = f.read_text(encoding="utf-8", errors="replace")
        names = sorted({_base(x) for st in stanzas(text) if any(SNAPSHOT_HOST in u for u in st.get("uris", "").split())
                        for x in st.get("suites", "").split()})
        if len(names) == 1:                                   # (a snapshot address isn't one ubuntu_sources knows)
            rel = names[0]
            comps = next((s.get("components") for s in stanzas(text) if s.get("components")), "main restricted universe multiverse")
            keyring = next((s.get("signed-by") for s in stanzas(text) if s.get("signed-by")), "/usr/share/keyrings/ubuntu-archive-keyring.gpg")
            new = (f"Types: deb\nURIs: {ARCHIVE}\nSuites: {rel} {rel}-updates\nComponents: {comps}\nSigned-By: {keyring}\n\n"
                   f"Types: deb\nURIs: {SECURITY}\nSuites: {rel}-security\nComponents: {comps}\nSigned-By: {keyring}\n")
            import huginn_store
            huginn_store.write_text(f, new, mode=0o644)
            changed = True
    conf = root / "etc/apt/apt.conf.d/90huginn"
    if conf.is_file():
        text = conf.read_text(encoding="utf-8", errors="replace")
        if LOOSE.search(text):
            import huginn_store
            huginn_store.write_text(conf, LOOSE.sub("", text).replace("\n\n\n", "\n\n"), mode=0o644)
            changed = True
    return changed


def next_release(root, rels: list = None) -> tuple:
    """(the release this computer is on {name, version, lts} (version "" when the list doesn't know it), the next one
    for its track or None)."""
    root = Path(root)
    rels = read_releases(root / RELEASES) if rels is None else rels
    now = ubuntu_sources(root)["release"]
    names = [r["name"] for r in rels]
    if now not in names:
        return {"name": now, "version": "", "lts": False}, None
    i = names.index(now)
    how = track(root)
    later = rels[i + 1:]
    if how == "stay" or not later:
        return rels[i], None
    if how == "lts":
        return rels[i], next((r for r in later if r["lts"]), None)
    return rels[i], later[0]


def retarget(text: str, kind: str, old: str, new: str, uris: dict = None) -> str:
    """A sources file's Ubuntu entries for release `new` instead of `old` (each pocket kept); other entries as they
    were. `uris` swaps archive addresses (for a release in or out of old-releases)."""
    uris = uris or {}
    swap = lambda w: uris.get(w.rstrip("/"), w)                         # noqa: E731
    suite = lambda s: new + s[len(old):] if _base(s) == old else s       # noqa: E731
    out = []
    if kind == "deb822":
        for para in re.split(r"\n\s*\n", text.strip("\n")):
            fields = stanzas(para)
            mine = bool(fields) and any(is_ubuntu(u) for u in fields[0].get("uris", "").split())
            lines = []
            for line in para.splitlines():
                k, sep, v = line.partition(":")
                if mine and sep and not line.lstrip().startswith("#") and k.strip().lower() == "suites":
                    line = f"{k}: " + " ".join(suite(s) for s in v.split())
                elif mine and sep and not line.lstrip().startswith("#") and k.strip().lower() == "uris":
                    line = f"{k}: " + " ".join(swap(u) for u in v.split())
                lines.append(line)
            out.append("\n".join(lines))
        return "\n\n".join(out) + "\n"
    for line in text.splitlines():
        got = _words(line)
        if got and is_ubuntu(got[1]):
            words = line.split("#", 1)[0].split()
            words[got[3]], words[got[3] + 1] = swap(words[got[3]]), suite(words[got[3] + 1])
            line = " ".join(words)
        out.append(line)
    return "\n".join(out) + "\n"


def other_sources(root) -> list:
    """Software sources besides Ubuntu's that are on (relative paths): a move leaves them out, and turns them off."""
    root, out = Path(root), []
    for f in sorted((root / SOURCES).glob("*")) if (root / SOURCES).is_dir() else []:
        rel = str(f.relative_to(root))
        if f.name == "ubuntu.sources" or not f.is_file():
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if f.suffix == ".sources" and any(s.get("enabled", "yes").lower() != "no" for s in stanzas(text)):
            out.append(rel)
        elif f.suffix == ".list" and any(ln.split()[:1] in (["deb"], ["deb-src"]) for ln in text.splitlines()):
            out.append(rel)
    legacy = root / "etc/apt/sources.list"
    if legacy.is_file() and ubuntu_sources(root)["kind"] == "deb822":
        if any(ln.split()[:1] in (["deb"], ["deb-src"]) for ln in legacy.read_text(encoding="utf-8", errors="replace").splitlines()):
            out.append("etc/apt/sources.list")
    return out


def turn_off(text: str, kind: str, why: str) -> str:
    if kind == "deb822" or text.lstrip().startswith(("Types:", "types:")):
        paras = [p for p in re.split(r"\n\s*\n", text.strip("\n")) if p.strip()]
        fixed = []
        for p in paras:
            lines = [ln for ln in p.splitlines() if ln.partition(":")[0].strip().lower() != "enabled"]
            fixed.append("\n".join(lines + [f"Enabled: no\n# {why}"]))
        return "\n\n".join(fixed) + "\n"
    return "\n".join(f"# {why}: {ln}" if ln.split()[:1] in (["deb"], ["deb-src"]) else ln for ln in text.splitlines()) + "\n"


# ------------------------------------------------------------------------------------------------ apt, on the side
def apt_side(stage_rel: str = STAGE) -> list:
    """apt's options for working with the new release's lists and packages beside the system's own: its own sources,
    lists and cache folder, so the running system's apt sees nothing of it."""
    s = sys_path(stage_rel)
    return ["-o", "Dir::Etc::SourceList=/dev/null", "-o", f"Dir::Etc::SourceParts={s}/sources.list.d", "-o", f"Dir::State::Lists={s}/lists",
            "-o", f"Dir::Cache={s}/cache", "-o", "Acquire::Languages=none", "-o", "APT::Get::Always-Include-Phased-Updates=true"]


def parse_simulation(text: str) -> dict:
    """apt-get -s full-upgrade's words: {upgrade: {name: (old, new)}, new: {name: version}, remove: [names],
    held: [names kept back], counts}."""
    up, new, gone, held = {}, {}, [], []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^Inst (\S+) (?:\[([^\]]+)\] )?\((\S+)", line)
        if m:
            name = m.group(1).split(":")[0]
            (up.__setitem__(name, (m.group(2), m.group(3))) if m.group(2) else new.__setitem__(name, m.group(3)))
            continue
        m = re.match(r"^Remv (\S+)", line)
        if m:
            gone.append(m.group(1).split(":")[0])
            continue
        if line.startswith("The following packages have been kept back:"):
            for more in lines[i + 1:]:
                if not more.startswith("  "):
                    break
                held += [w.split(":")[0] for w in more.split()]
    counts = re.search(r"(\d+) upgraded, (\d+) newly installed, (\d+) to remove and (\d+) not upgraded", text)
    return {"upgrade": up, "new": new, "remove": sorted(set(gone)), "held": sorted(set(held)),
            "counts": [int(x) for x in counts.groups()] if counts else [len(up), len(new), len(set(gone)), len(set(held))]}


def parse_size(text: str, what: str) -> int:
    """'Need to get 2,144 MB of archives' (what="get") or 'After this operation, 959 MB of additional disk space'
    (what="after"; freed space comes out negative) in bytes, or -1 when apt didn't say."""
    unit = {"B": 1, "kB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3}
    if what == "get":
        m = re.search(r"Need to get ([\d.,]+) (B|kB|MB|GB)", text)
        sign = 1
    else:
        m = re.search(r"After this operation, ([\d.,]+) (B|kB|MB|GB) (of additional disk space will be used|disk space will be freed)", text)
        sign = -1 if m and "freed" in m.group(3) else 1
    if not m:
        return -1
    return sign * int(float(m.group(1).replace(",", "")) * unit[m.group(2)])


def candidates(text: str) -> dict:
    """apt-cache policy's words: {package: candidate version or ""}."""
    out, name = {}, None
    for line in text.splitlines():
        if line and not line.startswith(" ") and line.endswith(":"):
            name = line[:-1].split(":")[0]
            out.setdefault(name, "")
        elif name and line.strip().startswith("Candidate:"):
            v = line.split(":", 1)[1].strip()
            out[name] = "" if v == "(none)" else v
    return out


def needed_libs(path: Path) -> list:
    """The shared libraries a 64-bit program asks for (its ELF DT_NEEDED entries), read from the file itself."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return []
    if data[:4] != b"\x7fELF" or data[4] != 2:
        return []
    e = "<" if data[5] == 1 else ">"
    try:
        phoff, = struct.unpack_from(e + "Q", data, 0x20)
        phentsize, phnum = struct.unpack_from(e + "HH", data, 0x36)
        loads, dyn = [], None
        for i in range(phnum):
            p_type, _flags, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _align = struct.unpack_from(e + "IIQQQQQQ", data, phoff + i * phentsize)
            if p_type == 1:
                loads.append((p_vaddr, p_offset, p_filesz))
            elif p_type == 2:
                dyn = (p_offset, p_filesz)
        if not dyn:
            return []
        names, strtab = [], None
        for off in range(dyn[0], dyn[0] + dyn[1], 16):
            tag, val = struct.unpack_from(e + "qQ", data, off)
            if tag == 0:
                break
            if tag == 1:
                names.append(val)
            elif tag == 5:
                strtab = val
        base = next((strtab - v + o for v, o, sz in loads if strtab is not None and v <= strtab < v + sz), None)
        if base is None:
            return []
        return [data[base + n:data.index(b"\0", base + n)].decode("utf-8", "replace") for n in names]
    except (struct.error, ValueError):
        return []


def lib_packages(root, libs: list, runner) -> dict:
    """{library: the package it comes from} for libraries in the usual places (dpkg's records)."""
    paths = [f"{d}/{lib}" for lib in libs for d in ("/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu", "/usr/lib", "/lib")]
    _code, text = runner(["dpkg", "-S"] + paths, 120)
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([a-z0-9][a-z0-9+.:-]*(?:, [a-z0-9][a-z0-9+.:-]*)*): (\S+)$", line)
        if m and not line.startswith("diversion"):
            out.setdefault(Path(m.group(2)).name, m.group(1).split(",")[0].split(":")[0])
    return out


# ------------------------------------------------------------------------------------------------ state
def load(root) -> dict:
    try:
        got = json.loads((Path(root) / STATE).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save(root, **changes) -> dict:
    st = load(root)
    st.update(changes)
    osu._put(json.dumps(st, indent=1).encode(), Path(root) / STATE, 0o644)
    return st


def is_set(root) -> bool:
    """A move is set for the next start (the /system-update link points at it)."""
    link = Path(root) / UPDATE_LINK
    try:
        return link.is_symlink() and os.readlink(link).rstrip("/") in (sys_path(STAGE), STAGE)
    except OSError:
        return False


def on_power(root) -> tuple:
    """(fine to move now, why not): a laptop on its battery with little left isn't moved."""
    supplies = Path(root) / "sys/class/power_supply"
    mains, battery = [], []
    for s in sorted(supplies.iterdir()) if supplies.is_dir() else []:
        kind = (s / "type").read_text().strip() if (s / "type").is_file() else ""
        if kind == "Mains":
            mains.append((s / "online").read_text().strip() == "1" if (s / "online").is_file() else False)
        elif kind == "Battery" and (s / "capacity").is_file():
            try:
                battery.append(int((s / "capacity").read_text().strip()))
            except ValueError:
                pass
    if any(mains) or not battery:
        return True, ""
    if min(battery) < 40:
        return False, f"The battery had {min(battery)}% left, so Ubuntu wasn't moved: plug the computer in, then choose Move When I Restart again."
    return True, ""


# ------------------------------------------------------------------------------------------------ getting it ready
def fetch_tree(root, get, stage: Path, log) -> tuple:
    """The newest Huginn OS on this system's branch, unpacked and checked in `stage`/tree: (folder, {sha, date, title})."""
    have = osu.source(root)
    new = osu.latest(have, get)
    log(f"Fetching Sunna OS {new['date']} ({new['sha'][:7]})…")
    data = get(f"https://codeload.github.com/{have['repo']}/tar.gz/{new['sha']}", 900, osu.MAX_TREE)
    kit = stage / "tree"
    if kit.exists():
        shutil.rmtree(kit)
    osu.unpack(data, kit)
    bad = osu.check_kit(kit)
    if bad:
        shutil.rmtree(kit, ignore_errors=True)
        raise Problem("The newest Sunna OS isn't sound, so nothing was made ready: " + "; ".join(bad[:3]) + ".")
    return kit, new


def stage(root, runner=osu.run, get=osu.fetch, log=print, kit: Path = None, room=None, forced: str = "", sha: str = "", qt_first: bool = False) -> dict:
    """Get the move to the next release ready, changing nothing of the running system. Returns the state's "staged"
    ({from, to, version, lts, tree, sha, packages, upgrade, new, remove, download, grows, qt, others}), or {} when
    there's no release to move to. `kit` is a Huginn OS tree to use instead of fetching the newest (with `sha`, its
    commit); `forced` a release name to move to whatever the track says, and `qt_first` lets a move go ahead before
    Huginn's Qt parts are built for the new Qt (both for the check script, which is where they get built)."""
    root = Path(root)
    if osu.is_live(root):
        raise Problem("This is Sunna OS running from the installation drive: install it, and the installed system moves with Ubuntu.")
    now, nxt = next_release(root)
    if kit is not None:
        rels = read_releases(Path(kit) / TREE_RELEASES)
        if forced:
            nxt = next((r for r in rels if r["name"] == forced), None)
    if nxt is None:
        save(root, checked=int(time.time()), problem="")
        return {}
    stage_dir = root / STAGE
    stage_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(stage_dir, 0o755)
    if kit is None:
        kit, new = fetch_tree(root, get, stage_dir, log)
    else:
        new = {"sha": sha or osu.source(root).get("commit", ""), "date": time.strftime("%Y-%m-%d"), "title": "this tree"}
    rels = read_releases(Path(kit) / TREE_RELEASES)
    if nxt["name"] not in [r["name"] for r in rels]:
        raise Problem(f"Sunna OS isn't ready for Ubuntu {nxt['version']} yet: it hasn't been checked on it. It moves once it has.")
    src = ubuntu_sources(root)
    text = (root / src["file"]).read_text(encoding="utf-8", errors="replace")
    side = stage_dir / "sources.list.d"
    if side.exists():
        shutil.rmtree(side)
    side.mkdir(parents=True)
    for sub in ("lists/partial", "cache/archives/partial"):
        (stage_dir / sub).mkdir(parents=True, exist_ok=True)
    # where the new release's packages are: Ubuntu's archive, or old-releases once it's past its support
    tries = [{u.rstrip("/"): ARCHIVE if "old-releases" in u else u for u in src["uris"]}]
    tries.append({u.rstrip("/"): OLD_RELEASES for u in src["uris"]})
    name = "ubuntu.sources" if src["kind"] == "deb822" else "ubuntu.list"
    for n, swap in enumerate(tries):
        (side / name).write_text(retarget(text, src["kind"], src["release"], nxt["name"], swap), encoding="utf-8")
        log(f"Fetching Ubuntu {nxt['version']}'s package lists…")
        code, out = runner(["apt-get", "update"] + apt_side(), 1800)
        errors = re.findall(r"^(?:E|Err):.*$", out, re.M)
        if code == 0 and not errors:
            break
        if n == len(tries) - 1 or not re.search(r"404|does not have a Release file|NODATA", out):
            said = (errors or out.strip().splitlines() or ["apt failed"])[-1]
            raise Problem(f"Ubuntu {nxt['version']}'s package lists couldn't be fetched ({said[:200]}). Nothing was changed.")
    want = osu.listed_packages(kit)
    _code, out = runner(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n"] + want, 120)
    have = {ln.split()[0].split(":")[0] for ln in out.splitlines() if ln.endswith(" installed")}
    missing = [p for p in want if p not in have]
    # the move, worked out by apt itself: first as it would do it, then with what it kept back named (a package
    # that newly needs another, like dbus with dbus-broker in 26.10, is kept back by a plain full upgrade)
    sim_args = ["apt-get", "-s"] + apt_side() + APT_KEEP + ["full-upgrade"]
    code, out = runner(sim_args + missing, 900)
    plan = parse_simulation(out)
    if code != 0:
        raise Problem("apt couldn't work out the move to Ubuntu " + nxt["version"] + " (" + (out.strip().splitlines() or ["apt failed"])[-1][:200] + "). Nothing was changed.")
    named = sorted(set(missing) | set(plan["held"]))
    if plan["held"]:
        code, out = runner(sim_args + named, 900)
        plan = parse_simulation(out)
        if code != 0:
            raise Problem("apt couldn't work out the move to Ubuntu " + nxt["version"] + " (" + (out.strip().splitlines() or ["apt failed"])[-1][:200] + "). Nothing was changed.")
    lost = sorted(set(plan["remove"]) & (set(want) | PROTECTED))
    if lost:
        raise Problem(f"Moving to Ubuntu {nxt['version']} would take away {', '.join(lost[:5])}, which Sunna OS needs, so it wasn't made ready. A later Sunna OS will know what to do.")
    comp = root / "usr/bin/huginn-compositor"
    libs = lib_packages(root, needed_libs(comp), runner) if comp.is_file() else {}
    _code, pol = runner(["apt-cache", "policy"] + apt_side() + sorted(set(want) | set(libs.values()) | {"libqt6core6t64"}), 300)
    cand = candidates(pol)
    gone = [p for p in want if not cand.get(p)]
    if gone:
        raise Problem(f"Ubuntu {nxt['version']} has no {', '.join(gone[:5])}, which Sunna OS needs: not ready to move yet.")
    lost_libs = sorted(lib for lib, pkg in libs.items() if not cand.get(pkg) or pkg in plan["remove"])
    if lost_libs:
        raise Problem(f"Sunna's compositor needs {', '.join(lost_libs[:4])}, which Ubuntu {nxt['version']} doesn't have: not ready to move yet.")
    qt = re.sub(r"^\d+:", "", cand.get("libqt6core6t64", ""))
    qt = re.match(r"\d+\.\d+\.\d+", qt).group(0) if re.match(r"\d+\.\d+\.\d+", qt) else ""
    if qt and not qt_first and (root / "usr/lib/x86_64-linux-gnu/qt6/plugins/platformthemes/libhuginntheme.so").is_file():
        parts, why = osu.qt_parts_for(kit, qt)
        if not parts:
            raise Problem(f"Sunna's Qt look isn't built for Ubuntu {nxt['version']}'s Qt {qt} yet ({why}): not ready to move yet.")
    code, sizes = runner(["apt-get", "--print-uris", "-y"] + apt_side() + APT_KEEP + ["full-upgrade"] + named, 900)
    download, grows = parse_size(sizes, "get"), parse_size(sizes, "after")
    # room: the packages fetched, and every file the new packages write, not just what the system grows by — the
    # restore point taken first keeps the old files, so replacing one frees nothing until the restore point goes
    _code, shown = runner(["apt-cache", "show", "--no-all-versions"] + apt_side() + sorted(set(plan["upgrade"]) | set(plan["new"])), 600)
    written = 1024 * sum(int(x) for x in re.findall(r"^Installed-Size: (\d+)$", shown, re.M))
    have_room = shutil.disk_usage(root).free if room is None else room
    need = max(download, 0) + max(written, grows, 0) + ROOM
    if have_room < need:
        raise Problem(f"Moving to Ubuntu {nxt['version']} needs {need / 1e9:.1f} GB free and there's {have_room / 1e9:.1f} GB: make some room (Settings › Storage), then try again.")
    log(f"Fetching Ubuntu {nxt['version']}: {len(plan['upgrade']) + len(plan['new'])} packages, {max(download, 0) / 1e9:.1f} GB…")
    code, out = runner(["apt-get", "-y", "--download-only"] + apt_side() + APT_KEEP + ["full-upgrade"] + named, 4 * 3600)
    if code != 0:
        raise Problem(f"Ubuntu {nxt['version']}'s packages couldn't all be fetched (" + (out.strip().splitlines() or ["apt failed"])[-1][:200] + "). Try again later: nothing was changed.")
    staged = {"from": now["name"], "fromVersion": now["version"], "to": nxt["name"], "version": nxt["version"], "lts": nxt["lts"],
              "tree": str(Path(kit).resolve()), "sha": new["sha"], "date": new["date"], "title": new.get("title", ""), "packages": named,
              "upgrade": len(plan["upgrade"]), "new": len(plan["new"]), "remove": plan["remove"][:40], "download": download, "grows": grows, "written": written, "qt": qt,
              "others": other_sources(root), "sources": name, "when": int(time.time())}
    save(root, staged=staged, checked=int(time.time()), problem="")
    return staged


def set_for_restart(root, on: bool = True) -> None:
    """Move at the next start (systemd's /system-update link pointing here), or not. A waiting PackageKit offline
    update gives way: the move brings every package up to date anyway."""
    root, link = Path(root), Path(root) / UPDATE_LINK
    if on:
        st = load(root).get("staged")
        if not isinstance(st, dict) or not (root / STAGE / "sources.list.d").is_dir():
            raise Problem("No move to a new Ubuntu is ready.")
        if link.is_symlink():
            target = os.readlink(link).rstrip("/")
            if target in (sys_path(PK_PREPARED), PK_PREPARED):
                (root / PK_PREPARED).unlink(missing_ok=True)       # (PackageKit's offline update: the move does it all)
            elif target not in (sys_path(STAGE), STAGE):
                raise Problem("Another update is waiting for the restart: restart once, then choose this again.")
            link.unlink()
        elif link.exists():
            raise Problem("Another update is waiting for the restart: restart once, then choose this again.")
        link.symlink_to(sys_path(STAGE))
    elif is_set(root):
        link.unlink()
    save(root, set=bool(on))


def forget_staged(root) -> None:
    set_for_restart(root, False)
    shutil.rmtree(Path(root) / STAGE, ignore_errors=True)
    save(root, staged=None, set=False)


# ------------------------------------------------------------------------------------------------ the move itself
class Points:
    """Restore points (huginn_snapshots.py), as the move uses them."""

    def __init__(self):
        import huginn_snapshots as snaps
        self.s = snaps

    def available(self) -> bool:
        return bool(self.s.system_device())

    def create(self, reason: str) -> int:
        return int(self.s.create(reason, mine=True)["n"])

    def undo(self, n: int) -> None:
        self.s.undo(n)

    def forget(self, n: int) -> None:
        self.s.forget(n)


def stream(argv: list, on_line, env: dict = None, timeout: float = 6 * 3600) -> int:
    """Run a command, handing each line it says to `on_line`."""
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", env={**os.environ, "LC_ALL": "C.UTF-8", **(env or {})})
    except OSError as err:
        on_line(str(err))
        return 127
    start = time.time()
    for line in p.stdout:
        on_line(line.rstrip("\n"))
        if time.time() - start > timeout:
            p.kill()
            return 124
    return p.wait()


def plymouth(runner, words: list) -> None:
    runner(["plymouth"] + words, 10)


def identity(root, kit: Path, codename: str) -> str:
    """Huginn OS's /etc/os-release for `codename`: the system's own if it is Huginn's (Ubuntu's base-files may have
    put Ubuntu's in its place through the link), else made from the tree's build settings."""
    path = Path(root) / "etc/os-release"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if not re.search(r"^ID=huginn-os$", text, re.M):
        build = {}
        try:
            for line in (Path(kit) / "config/build.conf").read_text(encoding="utf-8").splitlines():
                m = re.match(r'^([A-Z_]+)="?([^"#]*)"?', line)
                if m:
                    build[m.group(1)] = m.group(2).strip()
        except OSError:
            pass
        name, version = build.get("DISTRO_NAME", "Sunna OS"), build.get("DISTRO_VERSION", "")
        text = (f'NAME="{name}"\nPRETTY_NAME="{name} {version}"\nID={build.get("DISTRO_ID", "huginn-os")}\nID_LIKE="ubuntu debian"\n'
                f'VERSION_ID="{version}"\nVERSION_CODENAME={codename}\nUBUNTU_CODENAME={codename}\nBUILD_ID={time.strftime("%Y%m%d")}\n')
    for key in ("VERSION_CODENAME", "UBUNTU_CODENAME"):
        text = re.sub(rf"^{key}=.*$", f"{key}={codename}", text, flags=re.M) if re.search(rf"^{key}=", text, re.M) else text + f"{key}={codename}\n"
    return text


def move(root, runner=osu.run, streamer=stream, points: Points = None, log=print, real: bool = None) -> dict:
    """The move, at the start the person chose (or now, in the check script). Returns {moved, version, back, why}."""
    root = Path(root)
    real = str(root) == "/" if real is None else real
    st = load(root)
    staged = st.get("staged") if isinstance(st.get("staged"), dict) else None
    stage_dir = root / STAGE
    if not staged or not (stage_dir / "sources.list.d").is_dir():
        raise Problem("No move to a new Ubuntu is ready.")
    version = staged["version"]
    say = lambda text: (log(text), plymouth(runner, ["display-message", f"--text={text}"]) if real else None)       # noqa: E731
    fine, why = on_power(root)
    if not fine:
        return {"moved": False, "version": version, "back": False, "why": why, "later": True}
    kit = Path(staged["tree"])
    bad = osu.check_kit(kit) if kit.is_dir() else ["the fetched Sunna OS is gone"]
    if bad:
        raise Problem("The move to Ubuntu " + version + " isn't sound any more (" + bad[0] + "). Software Update gets it ready again.")
    points = points or Points()
    if not points.available():
        raise Problem("Moving to a new Ubuntu needs restore points (Sunna OS installed on btrfs, as the installer does), so it can go back if something goes wrong. This system has none.")
    if real:
        plymouth(runner, ["change-mode", "--system-upgrade"])
    say(f"Moving to Ubuntu {version}: making a restore point first…")
    try:
        n = points.create(f"Before Ubuntu {version}")
    except Exception as err:                                       # noqa: BLE001 (any failure here: nothing changed, say why)
        raise Problem(f"No restore point could be made ({err}), so Ubuntu wasn't moved. Nothing was changed.") from err
    keep = stage_dir / "before"
    if keep.exists():
        shutil.rmtree(keep)
    keep.mkdir(parents=True)
    src = ubuntu_sources(root)
    touched = [src["file"]] + list(staged.get("others") or [])
    for rel in touched:
        if (root / rel).is_file():
            (keep / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, keep / rel)
    lists = root / "var/lib/apt/lists"
    shutil.rmtree(keep / "lists", ignore_errors=True)
    if lists.is_dir():
        shutil.copytree(lists, keep / "lists", ignore=shutil.ignore_patterns("lock", "partial", "auxfiles"))
    os_release = identity(root, kit, staged["to"])

    def put_back():
        """Nothing of the system changed yet: the sources and lists as they were."""
        for rel in touched:
            if (keep / rel).is_file():
                osu._put(keep / rel, root / rel, 0o644)
        if (keep / "lists").is_dir():
            for f in lists.glob("*"):
                if f.is_file() and f.name != "lock":
                    f.unlink()
            for f in (keep / "lists").glob("*"):
                if f.is_file():
                    shutil.copy2(f, lists / f.name)
    # the sources: the other ones off, Ubuntu's the new release's; the lists are the ones fetched with them
    note = f"Sunna OS: off while moving to Ubuntu {version}; turn it on again once it has a version for {version}"
    for rel in staged.get("others") or []:
        f = root / rel
        if f.is_file():
            osu._put(turn_off(f.read_text(encoding="utf-8", errors="replace"), "deb822" if f.suffix == ".sources" else "list", note).encode(), f, 0o644)
    new_sources = (stage_dir / "sources.list.d" / staged["sources"]).read_text(encoding="utf-8")
    osu._put(new_sources.encode(), root / src["file"], 0o644)
    lists.mkdir(parents=True, exist_ok=True)
    for f in lists.glob("*"):
        if f.is_file() and f.name != "lock":
            f.unlink()
    for f in (stage_dir / "lists").glob("*"):
        if f.is_file() and f.name != "lock":
            shutil.copy2(f, lists / f.name)
    cache = ["-o", f"Dir::Cache::Archives={sys_path(STAGE)}/cache/archives"]
    args = APT_KEEP + cache + ["-o", "APT::Status-Fd=1"]
    named = list(staged.get("packages") or [])
    # everything there before dpkg changes anything (apt fetches what's missing first, if there's a network)
    code, out = runner(["apt-get", "-y", "--download-only"] + APT_KEEP + cache + ["full-upgrade"] + named, 3600, APT_ENV)
    if code != 0:
        put_back()
        try:
            points.forget(n)                                       # (nothing changed: the restore point isn't needed)
        except Exception:                                          # noqa: BLE001
            pass
        raise Problem(f"Ubuntu {version}'s packages weren't all there and couldn't be fetched (" + (out.strip().splitlines() or ["apt failed"])[-1][:160] + "). Nothing was changed: it is tried again at the next restart you choose.")
    last = {"pct": -1, "text": ""}

    def heard(line: str) -> None:
        m = re.match(r"^pmstatus:[^:]*:([\d.]+):(.*)$", line)
        if m:
            pct = int(float(m.group(1)))
            if pct != last["pct"] and real:
                plymouth(runner, ["system-update", f"--progress={pct}"])
            last["pct"] = pct
        elif line.strip() and not line.startswith(("dlstatus:", "pmstatus:", "media-change:")):
            last["text"] = line.strip()
    say(f"Moving to Ubuntu {version}. This takes a while: leave the computer on.")
    code = streamer(["apt-get", "-y"] + args + ["full-upgrade"] + named, heard, APT_ENV)
    tries = 0
    while code != 0 and tries < 1:
        tries += 1
        say(f"Moving to Ubuntu {version}: mending a step that didn't work…")
        runner(["dpkg", "--configure", "-a", "--force-confdef", "--force-confold"], 3600, APT_ENV)
        runner(["apt-get", "-y", "-f"] + args + ["install"], 3600, APT_ENV)
        code = streamer(["apt-get", "-y"] + args + ["full-upgrade"] + named, heard, APT_ENV)
    if code != 0:
        say(f"The move to Ubuntu {version} didn't work: going back to how the computer was…")
        why = last["text"][:200] or "apt failed"
        try:
            points.undo(n)
            back = True
        except Exception as err:                                   # noqa: BLE001
            why += f"; going back didn't work either ({err}): pick “Before Ubuntu {version}” in the start-up menu's restore points"
            back = False
        save(root, staged=None, set=False, problem="", last={"moved": False, "version": version, "from": staged["fromVersion"], "back": back, "why": why, "point": n, "when": int(time.time())})
        shutil.rmtree(stage_dir, ignore_errors=True)
        return {"moved": False, "version": version, "back": back, "why": why}
    # Huginn OS on top: its identity, and its own files put in place again from the newest tree (the Ubuntu packages
    # may have replaced some, and its Qt parts are built for the new release's Qt)
    path = root / "etc/os-release"
    if path.is_symlink():
        path.unlink()
    osu._put(os_release.encode(), path, 0o644)
    say(f"Moving to Ubuntu {version}: putting Sunna OS in place…")
    done, failed = {}, []
    try:
        osu.save_state(root, staged={"sha": staged["sha"] or osu.source(root)["commit"] or "0" * 40, "date": staged["date"], "title": staged.get("title", ""), "news": [], "kit": str(kit), "packages": []})
        done = osu.apply(root, runner=runner, log=log)
        failed = list(done.get("failed") or [])
    except Problem as err:
        failed = [str(err)]
    osu.stamp_release(root, staged["date"])
    last = {"moved": True, "version": version, "to": staged["to"], "from": staged["fromVersion"], "point": n, "others": list(staged.get("others") or []),
            "huginn": failed[:3], "when": int(time.time())}
    save(root, staged=None, set=False, problem="", last=last)
    shutil.rmtree(stage_dir, ignore_errors=True)
    say(f"Sunna OS is on Ubuntu {version}. Restarting…")
    return dict(last, back=False, why="")


def view(root, demo: bool = False) -> dict:
    """What Software Update shows about Ubuntu (no root needed): {track, now {name, version, lts}, next, staged, set,
    last, problem, known}."""
    if demo:
        return {"known": True, "track": "every", "now": {"name": "resolute", "version": "26.04", "lts": True}, "next": {"name": "stonking", "version": "26.10", "lts": False},
                "staged": {"version": "26.10", "upgrade": 972, "new": 59, "download": 2144000000, "others": []}, "set": False, "last": {}, "problem": ""}
    root = Path(root)
    st = load(root)
    try:
        now, nxt = next_release(root)
        known = True
    except Problem:
        now, nxt, known = {}, None, False
    staged = st.get("staged") if isinstance(st.get("staged"), dict) else None
    return {"known": known, "track": track(root), "now": now, "next": nxt, "staged": {k: staged.get(k) for k in ("version", "to", "upgrade", "new", "download", "grows", "others", "remove")} if staged else None,
            "set": is_set(root), "last": st.get("last") if isinstance(st.get("last"), dict) else {}, "problem": str(st.get("problem") or "")}


def metered() -> bool:
    """NetworkManager says the connection is metered (or guesses so): big downloads wait."""
    code, out = osu.run(["busctl", "get-property", "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager", "Metered"], 10)
    return code == 0 and out.split()[-1:] in (["1"], ["3"])


def auto(root) -> str:
    """The timer's part: on its own, a move is only made ready (fetched), never made. Returns what it did."""
    root = Path(root)
    if track(root) == "stay" or not osu.auto_wanted(root):
        return ""
    st = load(root)
    _now, nxt = next_release(root)
    if nxt is None or (isinstance(st.get("staged"), dict) and st["staged"].get("to") == nxt["name"]):
        return ""
    if metered():
        return "The connection is metered: the next Ubuntu is fetched on another one."
    staged = stage(root, log=lambda t: print(t, flush=True))
    return f"Ready: Ubuntu {staged['version']}, when you choose (Software Update)." if staged else ""


# ------------------------------------------------------------------------------------------------ the command
def main(argv: list) -> int:
    what = argv[0] if argv else "ubuntu-look"
    root = Path(os.environ.get("HUGINN_OSUPDATE_ROOT") or "/")
    try:
        if what == "ubuntu-look":
            print(json.dumps(view(root)))
            return 0
        if os.geteuid() != 0 and str(root) == "/":
            print("This needs to be run as the administrator (Software Update asks for you).", file=sys.stderr)
            return 77
        if what in ("ubuntu-every", "ubuntu-lts", "ubuntu-stay"):
            set_conf(root, "ubuntu", what.split("-", 1)[1])
            if what == "ubuntu-stay":
                forget_staged(root)
            return 0
        if what == "ubuntu-stage":
            staged = stage(root, log=lambda t: print(t, flush=True))
            print(f"Ready: Ubuntu {staged['version']}. It goes in when you choose." if staged else "This computer is on the newest Ubuntu Sunna OS is ready for.")
            return 0
        if what == "ubuntu-move-at-restart":
            if not on_power(root)[0]:
                raise Problem("The battery is low: plug the computer in first.")
            set_for_restart(root, True)
            print(f"Ubuntu {load(root)['staged']['version']} goes in when the computer restarts.")
            return 0
        if what == "ubuntu-cancel":
            set_for_restart(root, False)
            return 0
        if what == "ubuntu-forget":
            forget_staged(root)
            return 0
        if what == "move-at-start":                                # systemd's system-update.target, through huginn-os-move.service
            link = root / UPDATE_LINK
            if not is_set(root):
                return 0                                           # (another offline update's link: not ours)
            link.unlink()                                          # first of all, so a failure never starts the move again and again
            try:
                done = move(root, log=lambda t: print(t, flush=True))
                if done.get("later"):
                    save(root, problem=done["why"])
                print(json.dumps(done))
            except Problem as why:
                save(root, problem=str(why), set=False)
                print(str(why), file=sys.stderr)
            finally:
                if str(root) == "/":
                    osu.run(["systemctl", "reboot"], 60)
            return 0
        print("huginn-os-update: ubuntu-look | ubuntu-every | ubuntu-lts | ubuntu-stay | ubuntu-stage | ubuntu-move-at-restart | ubuntu-cancel | ubuntu-forget | move-at-start", file=sys.stderr)
        return 64
    except Problem as why:
        try:
            if what == "ubuntu-stage" and (os.geteuid() == 0 or str(root) != "/"):
                save(root, problem=str(why), checked=int(time.time()))
        except OSError:
            pass
        print(str(why), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
