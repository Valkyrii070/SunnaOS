"""Huginn OS's restore points: a copy of the system before each change to its software, to go back to.

The installer puts Huginn OS on btrfs, in subvolumes: @ (the system, mounted at /), @home (your files, never touched by
going back), @snapshots (the restore points) and @swap. A restore point is a read-only snapshot of @, taken in a
moment and taking room only for what changes after it. Going back renames @ out of the way (kept as
@before-undo-<when>, until Settings › Software Update tidies it) and makes a writable copy of the restore point the
new @, which the next start uses. With an encrypted disk the kernels live on a plain /boot that isn't snapshotted, so
each restore point keeps a copy of its kernel there too.

Restore points are taken by themselves before apt changes anything (an apt hook: DPkg::Pre-Invoke, which Software
Update's PackageKit runs too), at most one every ten minutes; Settings can make one too. The start-up menu lists them
("Huginn OS restore points"): starting one goes back first (the initramfs does it: huginn.undo=N), for a system that won't
start after an update.

Earlier versions of your files: every hour, a read-only snapshot of @home goes into /home/.versions (inside @home, so
it's yours to read with your own permissions and nobody else's; snapshots don't take in each other, nor caches and
game libraries, which the installer makes subvolumes of their own). Kept: every one from the last day, then one a day
for a week; fewer when the disk runs short. Files' Earlier Versions… reads them.

    huginn-snapshot list                    the restore points, as JSON (also kept in /var/lib/huginn/snapshots.json)
    huginn-snapshot create [reason]         a restore point now
    huginn-snapshot auto                    the apt hook: one now unless one was made in the last ten minutes
    huginn-snapshot undo N                  go back to restore point N (at the next start)
    huginn-snapshot forget N                remove a restore point
    huginn-snapshot tidy                    remove what going back left behind (@before-undo-…)
    huginn-snapshot menu                    write the start-up menu's list again
    huginn-snapshot finish                  at start-up: after going back from the start-up menu, put /boot in order
    huginn-snapshot home                    the hourly snapshot of your files, and thinning out the older ones
"""
import contextlib
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KEEP = 6                     # restore points kept (the oldest go first; one you made yourself is kept over automatic ones)
MINE_KEEP = 10               # of those you made yourself, at most this many (the oldest go)
BOOT_KEEP = 3                # of those, how many keep a kernel on a separate /boot (it has 1.5 GB)
AUTO_GAP = 600               # seconds: apt runs dpkg several times for one change
STATE = Path("/var/lib/huginn/snapshots.json")
MENU = "huginn-snapshots.cfg"
LOCK = Path("/run/huginn-snapshot")    # (its .lock beside it; gone at each start, as any holder is)
WAIT = 300                   # seconds for another program to finish with the restore points (going back runs update-grub)
AUTO_WAIT = 60               # …and for the apt hook, which never keeps apt waiting long


class Problem(Exception):
    pass


@contextlib.contextmanager
def one_at_a_time(wait: float = WAIT):
    """Only one program at a time works on the restore points: from choosing a number to the clear-out, the list and
    the start-up menu (the apt hook and Settings could choose the same number, or clear out one still being made).
    Never taken twice by one program: what's marked @alone doesn't call anything else that is. The programs run
    meanwhile don't inherit it, and it goes with whoever held it, however they end."""
    import huginn_store
    try:
        with huginn_store.locked(LOCK, wait):
            yield
    except huginn_store.Busy:
        raise Problem("Another restore point is still being made or removed. Try again in a few minutes.") from None


def alone(change):
    @functools.wraps(change)
    def one(*args, **kw):
        with one_at_a_time():
            return change(*args, **kw)
    return one


def run(cmd: list, check: bool = True, timeout: int = 600) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=dict(os.environ, LC_ALL="C"))
    if check and r.returncode != 0:
        raise Problem(f"{Path(cmd[0]).name}: {(r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else 'exit ' + str(r.returncode)}")
    return r.stdout


def mount_of(path: str = "/") -> dict:
    """What's mounted at `path`: {"source", "fstype", "options", "subvol"} (source without btrfs' [/subvol] tail)."""
    try:
        data = json.loads(run(["findmnt", "-J", "-o", "SOURCE,FSTYPE,OPTIONS,TARGET", "--mountpoint", path]))
        fs = data["filesystems"][0]
    except (Problem, ValueError, KeyError, IndexError, OSError):
        return {}
    opts = fs.get("options") or ""
    sub = re.search(r"(?:^|,)subvol=([^,]+)", opts)
    return {"source": re.sub(r"\[.*\]$", "", fs.get("source") or ""), "fstype": fs.get("fstype", ""), "options": opts,
            "subvol": sub.group(1) if sub else ""}


def system_device() -> str:
    """The btrfs device the system runs from, if it's laid out for restore points (/ is subvolume @); else ""."""
    root = mount_of("/")
    if root.get("fstype") != "btrfs" or root.get("subvol").strip("/") != "@":
        return ""
    return root["source"]


def separate_boot() -> bool:
    boot = mount_of("/boot")
    return bool(boot) and boot.get("fstype") != "btrfs"


@contextlib.contextmanager
def top_level(dev: str):
    """The btrfs file system's top (subvolid 5), where @, @home and @snapshots sit, mounted for a moment."""
    where = Path(tempfile.mkdtemp(prefix="huginn-top-", dir="/run" if os.access("/run", os.W_OK) else None))
    run(["mount", "-t", "btrfs", "-o", "subvolid=5", dev, str(where)])
    try:
        yield where
    finally:
        subprocess.run(["umount", str(where)], capture_output=True)
        with contextlib.suppress(OSError):
            where.rmdir()


def read_points(top: Path) -> list:
    out = []
    folder = top / "@snapshots"
    if not folder.is_dir():
        return out
    for d in folder.iterdir():
        if not d.name.isdigit() or not (d / "snapshot").is_dir():
            continue
        try:
            info = json.loads((d / "info.json").read_text())
        except (OSError, ValueError):
            info = {}
        out.append({"n": int(d.name), "date": float(info.get("date") or d.stat().st_mtime), "reason": info.get("reason") or "A restore point",
                    "kernel": info.get("kernel", ""), "mine": bool(info.get("mine")), "bootCopy": bool(info.get("bootCopy"))})
    return sorted(out, key=lambda p: p["n"], reverse=True)


def leftovers(top: Path) -> list:
    return sorted(p.name for p in top.iterdir() if p.name.startswith(("@before-undo-", "@going-back-")))


def save_state(points: list, left: list, state: Path = STATE) -> None:
    """What Settings shows, readable without root."""
    try:
        import huginn_store
        huginn_store.write_json(state, {"points": points, "leftovers": left, "updated": time.time()}, mode=0o644, indent=1)
    except OSError:
        pass


def subvolume_delete(path: Path) -> None:
    run(["btrfs", "subvolume", "delete", str(path)])


def prune(top: Path, boot: Path = None, keep: int = KEEP, boot_keep: int = BOOT_KEEP) -> None:
    """Keep the newest `keep` restore points (ones made by you before automatic ones), and kernel copies for the
    newest `boot_keep` of them."""
    points = read_points(top)
    autos = [p for p in points if not p["mine"]]
    mine = [p for p in points if p["mine"]]
    # automatic ones go first; yours too once there are more than MINE_KEEP of them, oldest first (they were never
    # taken away, and each one holds the whole system as it was)
    while len(points) > keep and (autos or len(mine) > MINE_KEEP):
        gone = autos.pop() if autos else mine.pop()            # the oldest
        points.remove(gone)
        d = top / "@snapshots" / str(gone["n"])
        subvolume_delete(d / "snapshot")
        shutil.rmtree(d, ignore_errors=True)
    if boot is not None and (boot / "huginn-snapshots").is_dir():
        wanted = {str(p["n"]) for p in points[:boot_keep]}
        for d in (boot / "huginn-snapshots").iterdir():
            if d.name not in wanted:
                shutil.rmtree(d, ignore_errors=True)


@alone
def create(reason: str = "", dev: str = "", mine: bool = False, boot: Path = None, kernel: str = "", state: Path = STATE,
           menu: bool = True) -> dict:
    dev = dev or system_device()
    if not dev:
        raise Problem("Restore points need Sunna OS installed on btrfs (as the installer does). This system isn't.")
    import huginn_store
    if boot is None and separate_boot():
        boot = Path("/boot")
    kernel = kernel or boot_kernel(boot or Path("/boot"))
    with top_level(dev) as top:
        (top / "@snapshots").mkdir(exist_ok=True)
        if not (top / "@").is_dir():
            raise Problem("The system's subvolume (@) isn't where restore points expect it.")
        n = max([p["n"] for p in read_points(top)] + [0]) + 1
        d = top / "@snapshots" / str(n)
        d.mkdir(parents=True, exist_ok=True)
        try:
            run(["btrfs", "subvolume", "snapshot", "-r", str(top / "@"), str(d / "snapshot")])
        except Exception:
            with contextlib.suppress(OSError):
                d.rmdir()                                          # (its number, with nothing in it)
            raise
        info = {"n": n, "date": time.time(), "reason": reason or "A restore point", "kernel": kernel, "mine": mine, "bootCopy": False}
        if boot is not None:
            copied = boot / "huginn-snapshots" / str(n)
            try:
                copied.mkdir(parents=True, exist_ok=True)
                for name in (f"vmlinuz-{kernel}", f"initrd.img-{kernel}"):
                    if (boot / name).exists():
                        shutil.copy2(boot / name, copied / name)
                info["bootCopy"] = (copied / f"vmlinuz-{kernel}").exists()
            except OSError:
                shutil.rmtree(copied, ignore_errors=True)
        huginn_store.write_json(d / "info.json", info, mode=0o644, indent=1)
        prune(top, boot)
        points, left = read_points(top), leftovers(top)
    save_state(points, left, state)
    if menu:
        write_menu(points)
    return info


def boot_kernel(boot: Path) -> str:
    """The kernel a restore point starts: the one running, if its files are in /boot (they are, normally), else the
    newest there. (Inside the installer, or a chroot, the running kernel can be another system's.)"""
    running = os.uname().release
    if (boot / f"vmlinuz-{running}").exists():
        return running
    found = sorted((p.name[len("vmlinuz-"):] for p in boot.glob("vmlinuz-*")),
                   key=lambda v: [int(x) if x.isdigit() else x for x in re.split(r"[.-]", v)])
    return found[-1] if found else running


def auto(reason: str = "Before software was installed or updated") -> dict:
    """The apt hook: never stops apt; skips when the last restore point is under ten minutes old, and while Huginn OS
    is being installed (the installer makes the first one itself, at the end)."""
    if os.environ.get("HUGINN_INSTALLING"):
        return {}
    dev = system_device()
    if not dev:
        return {}
    with one_at_a_time(AUTO_WAIT):
        try:                                                      # (looked at only now: one may have been made while waiting)
            recent = json.loads(STATE.read_text()).get("points", [])
        except (OSError, ValueError):
            recent = []
        if recent and time.time() - max(p["date"] for p in recent) < AUTO_GAP:
            return {}
        return create.__wrapped__(reason, dev, state=STATE)


@alone
def undo(n: int, dev: str = "", boot: Path = None, state: Path = STATE, finish_boot: bool = True) -> dict:
    """Make restore point n the system the next start runs. The system as it is now is kept beside it."""
    dev = dev or system_device()
    if not dev:
        raise Problem("This system has no restore points.")
    if boot is None and separate_boot():
        boot = Path("/boot")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with top_level(dev) as top:
        src = top / "@snapshots" / str(n) / "snapshot"
        if not src.is_dir():
            raise Problem(f"Restore point {n} isn't there any more.")
        point = next((p for p in read_points(top) if p["n"] == n), {})
        # the copy first, under a name of its own; then the two renames back to back. Power lost before them changes
        # nothing (a stray @going-back-… to tidy); between them, the start-up's own step (huginn-undo) finds no @ and
        # exactly one @before-undo-… and puts it back. (It used to move @ aside and then make the copy: power lost in
        # between left no @ at all, and a computer that needed a live USB and a shell to start again.)
        fresh = top / f"@going-back-{stamp}"
        run(["btrfs", "subvolume", "snapshot", str(src), str(fresh)])
        try:
            os.rename(top / "@", top / f"@before-undo-{stamp}")
            os.rename(fresh, top / "@")
        except OSError as err:
            if not (top / "@").exists() and (top / f"@before-undo-{stamp}").exists():
                os.rename(top / f"@before-undo-{stamp}", top / "@")
            run(["btrfs", "subvolume", "delete", str(fresh)])
            raise Problem(f"Couldn't put the restore point in place ({err.strerror or err}); nothing was changed.")
        if boot is not None and finish_boot:
            try:
                boot_from(top / "@", boot, n, point.get("kernel", ""))
            except (OSError, subprocess.SubprocessError) as err:
                # /boot full or failing: the swap is put back, so the next start isn't half one system, half another
                run(["btrfs", "subvolume", "delete", str(top / "@")])
                os.rename(top / f"@before-undo-{stamp}", top / "@")
                raise Problem(f"Couldn't make the restore point start ({getattr(err, 'strerror', None) or err}); nothing was changed.")
        points, left = read_points(top), leftovers(top)
    save_state(points, left, state)
    return {"n": n, "restart": True, "kept": f"@before-undo-{stamp}"}


def boot_from(system: Path, boot: Path, n: int, kernel: str) -> None:
    """A separate /boot, after going back: the restore point's kernel back on it, and kernels the restored system
    has no modules for taken off, then GRUB's list written again from inside the restored system."""
    copied = boot / "huginn-snapshots" / str(n)
    if kernel and copied.is_dir():
        for f in copied.iterdir():
            if not (boot / f.name).exists():
                shutil.copy2(f, boot / f.name)
    have = {p.name for p in (system / "lib/modules").iterdir()} if (system / "lib/modules").is_dir() else set()
    if not have:
        return
    for k in (boot.glob("vmlinuz-*")):
        version = k.name[len("vmlinuz-"):]
        if version not in have:
            for name in (f"vmlinuz-{version}", f"initrd.img-{version}", f"System.map-{version}", f"config-{version}"):
                with contextlib.suppress(OSError):
                    (boot / name).unlink()
    for link, prefix in (("vmlinuz", "vmlinuz-"), ("initrd.img", "initrd.img-")):
        newest = sorted((p.name for p in boot.glob(prefix + "*")), key=_vkey)
        if newest:
            q = boot / link
            with contextlib.suppress(OSError):
                q.unlink()
            with contextlib.suppress(OSError):
                q.symlink_to(newest[-1])
    if (system / "usr/sbin/update-grub").exists() and (system / "proc").is_dir():
        binds = []
        try:
            for what in ("/dev", "/proc", "/sys", "/run"):
                run(["mount", "--bind", what, str(system / what.lstrip("/"))])
                binds.append(system / what.lstrip("/"))
            run(["mount", "--bind", str(boot), str(system / "boot")])
            binds.append(system / "boot")
            efi = mount_of("/boot/efi")
            if efi:
                run(["mount", "--bind", "/boot/efi", str(system / "boot/efi")])
                binds.append(system / "boot/efi")
            run(["chroot", str(system), "update-grub"], check=False, timeout=900)
        finally:
            for b in reversed(binds):
                subprocess.run(["umount", "-l", str(b)], capture_output=True)


def _vkey(name: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", name))


@alone
def forget(n: int, dev: str = "", state: Path = STATE) -> None:
    dev = dev or system_device()
    if not dev:
        raise Problem("This system has no restore points.")
    with top_level(dev) as top:
        d = top / "@snapshots" / str(n)
        if (d / "snapshot").is_dir():
            subvolume_delete(d / "snapshot")
        shutil.rmtree(d, ignore_errors=True)
        points, left = read_points(top), leftovers(top)
    shutil.rmtree(Path("/boot/huginn-snapshots") / str(n), ignore_errors=True)
    save_state(points, left, state)
    write_menu(points)


@alone
def tidy(dev: str = "", state: Path = STATE) -> int:
    """Remove the systems going back left behind (@before-undo-…)."""
    dev = dev or system_device()
    if not dev:
        return 0
    with top_level(dev) as top:
        gone = 0
        for name in leftovers(top):
            # a subvolume holding others (systemd makes /var/lib/machines one) can't go until they have
            inner = [line.split(" path ", 1)[1] for line in run(["btrfs", "subvolume", "list", "-o", str(top / name)], check=False).splitlines()
                     if " path " in line]
            for path in sorted(inner, key=len, reverse=True):
                subprocess.run(["btrfs", "subvolume", "delete", str(top / path)], capture_output=True)
            subvolume_delete(top / name)
            gone += 1
        points, left = read_points(top), leftovers(top)
    save_state(points, left, state)
    return gone


# ---------------------------------------------------------------------------------------------- the start-up menu
def kernel_args(cmdline: str = None) -> str:
    """This start's kernel arguments, for starting a restore point the same way (minus GRUB's own and ours)."""
    if cmdline is None:
        try:
            cmdline = Path("/proc/cmdline").read_text()
        except OSError:
            cmdline = ""
    # each word as it would go on a kernel line and nothing more: they're written into GRUB's menu file, where a quote,
    # a brace, a $ or a ; would be read as its script (and a one-off word like init= or single isn't carried over)
    safe = re.compile(r"[A-Za-z0-9_.,:/=@+%-]+")
    one_off = ("BOOT_IMAGE=", "huginn.undo=", "rootflags=", "initrd=", "init=", "rdinit=", "systemd.unit=", "break=")
    keep = [a for a in cmdline.split() if safe.fullmatch(a) and not a.startswith(one_off) and a not in ("single", "emergency", "rescue", "1", "s", "S")]
    return " ".join(keep + ["rootflags=subvol=@"])


def plain_reason(text: str) -> str:
    """A restore point's name as one plain line. It's written into GRUB's menu, where a new line, a quote, a brace or
    a $ would be read as part of the menu's own script."""
    text = "".join(ch if ch.isprintable() and ch not in "'\"`\\{}$;|&<>" else " " for ch in str(text))
    return " ".join(text.split())[:80]


def menu_text(points: list, fs_uuid: str, boot_uuid: str, args: str) -> str:
    """GRUB's submenu of restore points. With /boot inside btrfs each starts its own kernel from inside its snapshot;
    with a separate /boot, the kernel copy kept there for it."""
    if not points:
        return ""
    lines = ["# The restore points (huginn-snapshot writes this; /etc/grub.d/41_huginn_snapshots reads it).",
             "submenu 'Sunna OS restore points' --id huginn-restore-points {"]
    for p in points:
        when = time.strftime("%a %d %b %Y, %H:%M", time.localtime(p["date"]))
        title = f"{when}: {plain_reason(p.get('reason', ''))}"
        k = p.get("kernel", "")
        if not k:
            continue
        if boot_uuid:
            if not p.get("bootCopy"):
                continue
            where, base = boot_uuid, f"/huginn-snapshots/{p['n']}"
        else:
            where, base = fs_uuid, f"/@snapshots/{p['n']}/snapshot/boot"
        lines += [f"  menuentry '{title}' --class huginn {{",
                  "    insmod gzio", "    insmod part_gpt", "    insmod btrfs" if not boot_uuid else "    insmod ext2",
                  f"    search --no-floppy --fs-uuid --set=root {where}",
                  "    echo 'Going back to a restore point…'",
                  f"    linux {base}/vmlinuz-{k} {args} huginn.undo={p['n']}",
                  f"    initrd {base}/initrd.img-{k}",
                  "  }"]
    lines.append("}")
    return "\n".join(lines) + "\n"


def write_menu(points: list = None, grub_dir: Path = Path("/boot/grub")) -> None:
    root, boot = mount_of("/"), mount_of("/boot")
    uuid = run(["blkid", "-s", "UUID", "-o", "value", root.get("source", "")], check=False).strip() if root else ""
    boot_uuid = ""
    if boot and boot.get("fstype") != "btrfs":
        boot_uuid = run(["blkid", "-s", "UUID", "-o", "value", boot["source"]], check=False).strip()
    if points is None:
        try:
            points = json.loads(STATE.read_text()).get("points", [])
        except (OSError, ValueError):
            points = []
    if not grub_dir.is_dir():
        return
    text = menu_text(points, uuid, boot_uuid, kernel_args())
    target = grub_dir / MENU
    if text:
        import huginn_store
        huginn_store.write_text(target, text, mode=None)
    elif target.exists():
        target.unlink()


@alone
def finish() -> None:
    """At start-up: if the initramfs just went back to a restore point (it leaves /run/huginn-undone), put a separate
    /boot in order for the restored system and say so to the person (a notice Settings and the shell read)."""
    flag = Path("/run/huginn-undone")
    if not flag.exists():
        return
    try:
        n = int(flag.read_text().split()[0])
    except (OSError, ValueError, IndexError):
        n = 0
    dev = system_device()
    if dev and separate_boot():
        point = {}
        with top_level(dev) as top:
            point = next((p for p in read_points(top) if p["n"] == n), {})
        boot_from(Path("/"), Path("/boot"), n, point.get("kernel", ""))
    with contextlib.suppress(OSError):
        Path("/var/lib/huginn").mkdir(parents=True, exist_ok=True)
        Path("/var/lib/huginn/undone").write_text(json.dumps({"n": n, "at": time.time()}))
    if dev:
        with top_level(dev) as top:
            save_state(read_points(top), leftovers(top))
    flag.unlink(missing_ok=True)


# ------------------------------------------------------------------------------- earlier versions of your files
VERSIONS = Path("/home/.versions")
VERSION_STAMP = "%Y-%m-%d_%H%M"
KEEP_DAYS = 7
MIN_FREE = 0.10                                                   # fewer versions when the disk has less than this free


def home_ready(home: Path = Path("/home")) -> bool:
    m = mount_of(str(home))
    return m.get("fstype") == "btrfs" and m.get("subvol", "").strip("/") == "@home"


def version_dirs(versions: Path = VERSIONS) -> list:
    """(time, path) of each snapshot of your files, newest first."""
    out = []
    try:
        for d in versions.iterdir():
            try:
                out.append((time.mktime(time.strptime(d.name, VERSION_STAMP)), d))
            except ValueError:
                continue
    except OSError:
        return []
    return sorted(out, reverse=True)


def thin(stamps: list, now: float) -> set:
    """Which to keep, of [(time, key)]: all from the last day, then the newest of each day for a week."""
    keep, days = set(), set()
    for t, key in sorted(stamps, reverse=True):
        if now - t <= 86400:
            keep.add(key)
        elif now - t <= KEEP_DAYS * 86400:
            day = time.strftime("%Y-%m-%d", time.localtime(t))
            if day not in days:
                days.add(day)
                keep.add(key)
    return keep


def free_share(path: Path) -> float:
    try:
        st = os.statvfs(path)
        return st.f_bavail / st.f_blocks if st.f_blocks else 1.0
    except OSError:
        return 1.0


def home_version(home: Path = Path("/home"), now: float = None, check_mount: bool = True) -> dict:
    """The hourly snapshot of @home, then the older ones thinned out (and more of them while the disk is short)."""
    if check_mount and not home_ready(home):
        return {"skipped": "your files aren't on btrfs subvolume @home"}
    now = now or time.time()
    versions = home / ".versions"
    versions.mkdir(mode=0o755, exist_ok=True)
    name = time.strftime(VERSION_STAMP, time.localtime(now))
    made = ""
    if not (versions / name).exists():
        run(["btrfs", "subvolume", "snapshot", "-r", str(home), str(versions / name)])
        made = name
    have = version_dirs(versions)
    keep = thin([(t, str(d)) for t, d in have], now)
    removed = []
    for t, d in have:
        if str(d) not in keep:
            run(["btrfs", "subvolume", "delete", str(d)])
            removed.append(d.name)
    have = version_dirs(versions)
    while len(have) > 1 and free_share(home) < MIN_FREE:              # short of room: the oldest go first, the newest stays
        t, d = have.pop()
        run(["btrfs", "subvolume", "delete", str(d)])
        removed.append(d.name)
    return {"made": made, "removed": removed, "kept": len(version_dirs(versions))}


def main(argv: list) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "list":
        try:
            print(STATE.read_text())
        except OSError:
            print(json.dumps({"points": [], "leftovers": [], "available": bool(system_device())}))
        return 0
    if os.geteuid() != 0:
        print(json.dumps({"error": "Restore points need root (pkexec)."}))
        return 1
    try:
        if cmd == "auto":
            auto()
        elif cmd == "create":
            print(json.dumps(create(plain_reason(" ".join(rest)) or "Made by you", mine=True)))
        elif cmd == "undo" and rest and rest[0].isdigit():
            print(json.dumps(undo(int(rest[0]))))
        elif cmd == "forget" and rest and rest[0].isdigit():
            forget(int(rest[0]))
        elif cmd == "tidy":
            print(json.dumps({"removed": tidy()}))
        elif cmd == "menu":
            with one_at_a_time():
                write_menu()
        elif cmd == "finish":
            finish()
        elif cmd == "home":
            print(json.dumps(home_version()))
        else:
            print(__doc__)
            return 2
    except Problem as err:
        if cmd == "auto":                                         # never stops apt
            print(f"huginn-snapshot: {err}", file=sys.stderr)
            return 0
        print(json.dumps({"error": str(err)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
