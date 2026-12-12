"""The drives Files shows: the ones plugged in (USB sticks, SD cards, a removable SSD) and the ones inside the computer
that aren't Huginn OS's own (Windows' drive on a PC that has both, a second SSD for games or media). No Qt here: Files
(huginn_app.py) and the session (huginn_sessiond.py, which opens the kept ones at sign-in) both use it.

    read(tree)          lsblk's JSON → (plugged in, inside): each {dev, name, path, mounted, locked, lock, net, internal,
                        uuid, fs, bitlocker}
    mount(dev, …)       udisks opens it; an NTFS drive Windows didn't fully shut down (Fast Startup, or hibernated) is
                        opened read-only rather than not at all, and says why
    kept / keep         the drives inside the computer that were opened: opened again at sign-in, so a Steam library
                        or a project folder on them is there before anything looks for it

Opening a drive inside the computer is allowed without a password for an administrator at this computer
(/etc/polkit-1/rules.d/50-huginn-drives.rules); an encrypted one still needs its own password or key.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

LSBLK = ["lsblk", "-J", "-b", "-p", "-o", "NAME,LABEL,PARTLABEL,SIZE,MOUNTPOINTS,RM,HOTPLUG,FSTYPE,TYPE,PARTTYPE,UUID"]
LIVE_MOUNTS = ("/", "/boot", "/boot/efi", "/cdrom", "/rofs", "/home", "/var", "/srv", "/opt", "/usr", "/swap", "/.snapshots")
SYSTEM_PREFIXES = ("/run/live", "/usr/lib/live", "/boot/", "/snap/", "/var/", "/home/", "/.snapshots", "/swap/")
DATA_FS = {"ntfs", "ntfs3", "exfat", "vfat", "ext4", "ext3", "ext2", "btrfs", "xfs", "f2fs", "hfsplus", "udf", "iso9660"}
LOCKED_FS = {"crypto_LUKS", "BitLocker", "crypto_BITLK"}
NOT_DATA = {                                             # partitions that hold no files of anyone's
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",               # EFI system
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",               # Microsoft reserved
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",               # Windows recovery
    "21686148-6449-6e6f-744e-656564454649",               # BIOS boot
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f",               # Linux swap
    "0x27", "0x12", "0xef",                               # (the same on an MBR disk: hidden recovery, OEM, EFI)
}
GENERIC_LABELS = {"basic data partition", "microsoft basic data", "linux filesystem", "primary", "data", "new volume"}
READ_ONLY = ("Opened read-only: Windows didn't fully shut down (Fast Startup or hibernating leaves its drive in use). To change files "
             "here, turn off Fast Startup in Windows (Control Panel › Power Options › Choose what the power buttons do) and shut "
             "Windows down before starting Sunna OS.")
SMALL = 2 * 1024 ** 3                                    # an NTFS or FAT partition under 2 GB inside the PC: a recovery one


def human(n: int) -> str:
    size = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if size >= 10 or unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.0f} TB"


def _mounts(node: dict) -> list:
    m = node.get("mountpoints")
    if m is None:
        m = [node.get("mountpoint")]
    return [x for x in (m or []) if x]


def _system(spots: list, live: tuple = LIVE_MOUNTS) -> bool:
    return any(s in live or s == "[SWAP]" or s.startswith(SYSTEM_PREFIXES) for s in spots)


def _yes(v) -> bool:
    return v in (True, 1, "1", "true")


def _name(node: dict, size: str, fs: str, locked: bool) -> str:
    label = (node.get("label") or "").strip()
    if label:
        return label
    plabel = (node.get("partlabel") or "").strip()
    if plabel and plabel.lower() not in GENERIC_LABELS:
        return plabel
    if fs in ("BitLocker", "crypto_BITLK"):
        return f"{size} BitLocker Drive"
    return f"{size} {'Locked ' if locked else ''}Drive"


def read(tree: list, live: tuple = LIVE_MOUNTS) -> tuple:
    """(plugged in, inside the computer), from `lsblk -J -b -p -o …`'s blockdevices."""
    plugged, inside = [], []

    def system_below(node) -> bool:
        return _system(_mounts(node), live) or any(system_below(k) for k in node.get("children") or [])

    def walk(node, removable, lock="", lock_fs=""):
        if node.get("type") == "loop":
            return
        removable = removable or _yes(node.get("rm")) or _yes(node.get("hotplug"))
        kids = node.get("children") or []
        fs, dev, spots = node.get("fstype") or "", node.get("name") or "", _mounts(node)
        size_b = int(node.get("size") or 0)
        size = human(size_b)
        ptype = (node.get("parttype") or "").lower()
        if fs in LOCKED_FS and system_below(node):              # Huginn OS's own encrypted disk
            return
        locked = fs in LOCKED_FS and not kids
        usable = fs in DATA_FS and node.get("type") in ("part", "disk", "rom", "crypt")
        row = {"dev": dev, "name": _name(node, size, fs, locked), "path": spots[0] if spots else "", "mounted": bool(spots), "locked": locked,
               "lock": lock, "net": False, "internal": not removable, "uuid": node.get("uuid") or "", "fs": fs,
               "bitlocker": fs in ("BitLocker", "crypto_BITLK") or lock_fs in ("BitLocker", "crypto_BITLK"), "size": size}
        if removable:
            if locked or (usable and not _system(spots, live) and not kids):
                plugged.append(row)
        elif not _system(spots, live) and ptype not in NOT_DATA:
            small = fs in ("ntfs", "ntfs3", "vfat", "exfat") and size_b and size_b < SMALL
            if locked or (usable and not kids and not small):
                inside.append(row)
        for kid in kids:
            walk(kid, removable, dev if fs in LOCKED_FS else lock, fs if fs in LOCKED_FS else lock_fs)
    for node in tree:
        walk(node, False)
    return plugged, inside


def sh(args: list, timeout: int = 30, feed: str = None) -> tuple:
    """Run a command: (exit code, its output). Files passes its own, which tests replace."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=feed,
                           stdin=None if feed is not None else subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def lsblk(run=sh) -> list:
    code, out = run(LSBLK, 8)
    try:
        return json.loads(out).get("blockdevices", []) if code == 0 else []
    except (ValueError, AttributeError):
        return []


def mount(dev: str, fs: str = "", internal: bool = False, run=sh) -> tuple:
    """Open (mount) a drive: (path or "", note). A Windows drive Windows left in use is opened read-only, with a note
    saying how to make it writable. A drive inside the computer may ask for an administrator's password (one at this
    computer isn't asked: see the module's note); one plugged in never does."""
    args = ["udisksctl", "mount", "-b", dev] + ([] if internal else ["--no-user-interaction"])
    code, out = run(args, 120)
    if code == 0:
        return _path(out), ""
    if fs in ("ntfs", "ntfs3") and "not authorized" not in out.lower():
        code, out2 = run(args + ["-o", "ro"], 120)
        if code == 0:
            return _path(out2), READ_ONLY
    low = out.lower()
    if "not authorized" in low:
        return "", "Opening that drive needs an administrator's password."
    return "", "Couldn't open that drive." + (" It may be damaged, or use a format Sunna OS can't read." if "wrong fs type" in low or "unknown filesystem" in low else "")


def _path(out: str) -> str:
    """udisksctl's "Mounted /dev/sdb1 at /media/astrid/Games" → /media/astrid/Games."""
    text = out.strip().rstrip(".")
    return text.split(" at ", 1)[1].strip() if " at " in text else ""


def kept(prefs: Path) -> list:
    import huginn_store

    with huginn_store.locked(prefs, wait=5):
        got = huginn_store.read_json(prefs, {}).get("keepDrives")
    return [u for u in got if isinstance(u, str) and u][:16] if isinstance(got, list) else []


def keep(prefs: Path, uuid: str, on: bool, *, later=None, wait=5) -> None:
    """Remember (or forget) a drive inside the computer to open at sign-in, in Files' own preferences file."""
    if not uuid:
        return
    def change(data):
        got = data.get("keepDrives")
        now = [u for u in got if isinstance(u, str) and u != uuid] if isinstance(got, list) else []
        if on:
            now.append(uuid)
        data["keepDrives"] = now[-16:]

    if later is not None:
        later.change(change)
    else:
        import huginn_store
        huginn_store.update_json(prefs, change, wait=wait, mode=None)


def reopen_kept(prefs: Path, run=sh, tree: list = None) -> list:
    """At sign-in: open the drives inside the computer that were open before (unencrypted ones; an encrypted drive
    waits for its password in Files). [(uuid, path or "")]."""
    want = kept(prefs)
    if not want:
        return []
    _plugged, inside = read(lsblk(run) if tree is None else tree)
    out = []
    for uuid in want:
        d = next((x for x in inside if x["uuid"] == uuid), None)
        if d is None or d["locked"]:
            continue
        if d["mounted"]:
            out.append((uuid, d["path"]))
            continue
        path, _note = mount(d["dev"], d["fs"], internal=False, run=run)     # never a password prompt at sign-in
        out.append((uuid, path))
    return out
