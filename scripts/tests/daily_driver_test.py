"""A day on a gaming PC with Windows beside Huginn OS: the drives inside the computer in Files (Windows' drive, a games
SSD, a BitLocker drive, Windows left in use by Fast Startup), the remembered ones opened again at sign-in, the clock
kept as Windows keeps it (the Installer, and Settings › Date & Time), Windows in the boot menu when it's on another
disk, and the image's pieces for controllers and the keyring. udisks and timedatectl are stand-ins (no disks here).
Usage: daily_driver_test.py <kit root>   (never as root)"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = Path(sys.argv[3]) if UI else Path(tempfile.mkdtemp(prefix="daily-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=str(home / "run"))
(home / "run").mkdir(parents=True, exist_ok=True)
os.chmod(home / "run", 0o700)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import huginn_drives as hd  # noqa: E402

ok_n = bad_n = 0


def ok(name, cond, extra=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1
        print("ok  ", name)
    else:
        bad_n += 1
        print("FAIL", name, extra if extra != "" else "", flush=True)


ESP, MSR, WINRE, BASIC = ("c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "e3c9e316-0b5c-4db8-817d-f92df00215ae",
                          "de94bba4-06d1-4d40-a16a-bfd50179d6ac", "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7")
LINUX, SWAP = "0fc63daf-8483-4772-8e79-3d69d8477de4", "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f"
GB = 1000 ** 3                                           # (as drives are sold)
games_at = home / "media/Games"
win_at, vault_at = home / "media/Windows", home / "media/Vault"
for d_ in (games_at, win_at, vault_at):
    d_.mkdir(parents=True, exist_ok=True)


def part(name, fs, ptype, size, label="", plabel="", mounts=(), uuid="", kids=None, rm=False):
    n = {"name": name, "label": label or None, "partlabel": plabel or None, "size": size, "mountpoints": list(mounts) or [None],
         "rm": rm, "hotplug": rm, "fstype": fs or None, "type": "part", "parttype": ptype, "uuid": uuid or None}
    if kids:
        n["children"] = kids
    return n


def pc(games_mounted=False, win_mounted=False, vault_open=False, vault_mounted=False):
    """A desktop: Windows and Huginn OS on one NVMe, a games SSD, a BitLocker data drive, a USB stick, a snap."""
    vault_kids = [{"name": "/dev/mapper/bitlk-1", "label": "Vault", "size": 500 * GB, "mountpoints": [str(vault_at)] if vault_mounted else [None],
                   "rm": False, "hotplug": False, "fstype": "ntfs", "type": "crypt", "parttype": None, "uuid": "VAULT-NTFS"}] if vault_open else None
    return [
        {"name": "/dev/loop0", "size": 1 * GB, "mountpoints": ["/snap/core/1"], "rm": False, "hotplug": False, "fstype": "squashfs", "type": "loop"},
        {"name": "/dev/nvme0n1", "size": 2000 * GB, "mountpoints": [None], "rm": False, "hotplug": False, "type": "disk", "children": [
            part("/dev/nvme0n1p1", "vfat", ESP, 300 * 1024 ** 2, plabel="EFI system partition", mounts=["/boot/efi"], uuid="ESP1"),
            part("/dev/nvme0n1p2", "", MSR, 16 * 1024 ** 2, plabel="Microsoft reserved partition"),
            part("/dev/nvme0n1p3", "ntfs", BASIC, 900 * GB, label="Windows", plabel="Basic data partition", uuid="WIN-C",
                 mounts=[str(win_at)] if win_mounted else ()),
            part("/dev/nvme0n1p4", "ntfs", WINRE, 750 * 1024 ** 2, uuid="WINRE"),
            part("/dev/nvme0n1p5", "btrfs", LINUX, 1000 * GB, uuid="ROOT", mounts=["/", "/home", "/.snapshots", "/swap"]),
        ]},
        {"name": "/dev/sda", "size": 2000 * GB, "mountpoints": [None], "rm": False, "hotplug": False, "type": "disk", "children": [
            part("/dev/sda1", "ext4", LINUX, 2000 * GB, label="Games", uuid="GAMES-1", mounts=[str(games_at)] if games_mounted else ()),
        ]},
        {"name": "/dev/sdb", "size": 1000 * GB, "mountpoints": [None], "rm": False, "hotplug": False, "type": "disk", "children": [
            part("/dev/sdb1", "BitLocker", BASIC, 500 * GB, uuid="VAULT-BL", kids=vault_kids),
            part("/dev/sdb2", "swap", SWAP, 16 * GB, mounts=["[SWAP]"]),
        ]},
        {"name": "/dev/sdc", "size": 64 * GB, "mountpoints": [None], "rm": True, "hotplug": True, "type": "disk", "children": [
            part("/dev/sdc1", "exfat", "", 64 * GB, label="STICK", uuid="STICK-1", rm=True),
        ]},
    ]


# ================================================================================ opening one
class Udisks:
    """udisksctl and lsblk, as a stand-in: a mount that says what udisks says."""

    def __init__(self):
        self.calls, self.state, self.fail = [], {"games": False, "win": False, "vault": False, "vaultm": False}, {}

    def __call__(self, args, timeout=30, feed=None):
        self.calls.append((list(args), feed))
        if args[0] == "lsblk":
            s = self.state
            return 0, json.dumps({"blockdevices": pc(s["games"], s["win"], s["vault"], s["vaultm"])})
        if args[:2] == ["udisksctl", "mount"]:
            dev = args[args.index("-b") + 1]
            ro = "-o" in args and args[args.index("-o") + 1] == "ro"
            why = self.fail.get(dev)
            if why and not (ro and why == "dirty"):
                return 1, {"dirty": f"Error mounting {dev}: wrong fs type, bad option, bad superblock on {dev}",
                           "auth": "Error mounting: GDBus.Error:org.freedesktop.UDisks2.Error.NotAuthorizedCanObtain: Not authorized to perform operation"}[why]
            key = {"/dev/sda1": "games", "/dev/nvme0n1p3": "win", "/dev/mapper/bitlk-1": "vaultm"}[dev]
            self.state[key] = True
            return 0, f"Mounted {dev} at {dict(games=games_at, win=win_at, vaultm=vault_at)[key]}\n"
        if args[:2] == ["udisksctl", "unlock"]:
            if (feed or "").strip() not in ("huginn-test-only", "123456-123456-123456-123456-123456-123456-123456-123456"):
                return 1, "Error unlocking /dev/sdb1: Failed to activate device: Operation not permitted"
            self.state["vault"] = True
            return 0, "Unlocked /dev/sdb1 as /dev/mapper/bitlk-1.\n"
        if args[:2] == ["udisksctl", "unmount"]:
            dev = args[args.index("-b") + 1]
            self.state[{"/dev/sda1": "games", "/dev/nvme0n1p3": "win", "/dev/mapper/bitlk-1": "vaultm"}[dev]] = False
            return 0, f"Unmounted {dev}.\n"
        if args[:2] == ["udisksctl", "lock"]:
            self.state["vault"] = False
            return 0, "Locked /dev/sdb1.\n"
        return 127, f"{args[0]}: not here"


if not UI:
    # ================================================================================ which drives Files shows
    plugged, inside = hd.read(pc())
    names = [d["name"] for d in inside]
    ok("inside the computer: Windows' drive, the games SSD and the BitLocker drive", names == ["Windows", "Games", "500 GB BitLocker Drive"], names)
    ok("…not the EFI, reserved or recovery partitions, Sunna OS's own, swap or a snap", not any(d["dev"] in ("/dev/nvme0n1p1", "/dev/nvme0n1p2", "/dev/nvme0n1p4",
                                                                                                             "/dev/nvme0n1p5", "/dev/sdb2", "/dev/loop0") for d in inside + plugged))
    ok("…marked inside, with their identity and format", all(d["internal"] for d in inside) and inside[1]["uuid"] == "GAMES-1" and inside[1]["fs"] == "ext4", inside)
    bl = inside[2]
    ok("the BitLocker drive is locked, and says it's BitLocker", bl["locked"] and bl["bitlocker"] and bl["dev"] == "/dev/sdb1", bl)
    ok("the USB stick stays with the plugged-in ones", [d["name"] for d in plugged] == ["STICK"] and not plugged[0]["internal"], plugged)
    _p, inside = hd.read(pc(vault_open=True, vault_mounted=True))
    ok("unlocked: the drive inside it shows instead, linked to its lock", [d["dev"] for d in inside if "bitlk" in d["dev"] or d["dev"] == "/dev/sdb1"] == ["/dev/mapper/bitlk-1"]
       and next(d for d in inside if d["dev"] == "/dev/mapper/bitlk-1")["lock"] == "/dev/sdb1"
       and next(d for d in inside if d["dev"] == "/dev/mapper/bitlk-1")["bitlocker"], inside)
    luks_root = [{"name": "/dev/nvme1n1", "size": 1000 * GB, "type": "disk", "rm": False, "mountpoints": [None], "children": [
        part("/dev/nvme1n1p1", "vfat", ESP, 512 * 1024 ** 2, mounts=["/boot/efi"]),
        part("/dev/nvme1n1p2", "ext4", LINUX, 2 * GB, mounts=["/boot"]),
        part("/dev/nvme1n1p3", "crypto_LUKS", LINUX, 990 * GB, uuid="LUKS", kids=[
            {"name": "/dev/mapper/huginn-root", "size": 990 * GB, "type": "crypt", "fstype": "btrfs", "mountpoints": ["/", "/home"], "rm": False}])]}]
    ok("Sunna OS's own encrypted disk isn't offered", hd.read(luks_root) == ([], []), hd.read(luks_root))
    legacy = [{"name": "/dev/sdd", "size": 500 * GB, "type": "disk", "rm": False, "mountpoint": None, "children": [
        {"name": "/dev/sdd1", "label": None, "partlabel": "Basic data partition", "size": 500 * GB, "mountpoint": None, "rm": False, "fstype": "ntfs", "type": "part",
         "parttype": "0x7", "uuid": "D1"}]}]
    ok("an older lsblk (one mountpoint, MBR types), and a name from the size when there's no label", [d["name"] for d in hd.read(legacy)[1]] == ["500 GB Drive"], hd.read(legacy))


    u = Udisks()
    path, note = hd.mount("/dev/sda1", "ext4", internal=True, run=u)
    ok("a drive inside the computer opens, where udisks put it", path == str(games_at) and note == "", (path, note))
    ok("…and may ask an administrator (one plugged in never does)", "--no-user-interaction" not in u.calls[-1][0], u.calls)
    hd.mount("/dev/sdc1", "exfat", internal=False, run=lambda a, t=30, feed=None: (u.calls.append((a, feed)) or (0, "Mounted /dev/sdc1 at /media/x\n")))
    ok("…a USB stick still opens with no questions", "--no-user-interaction" in u.calls[-1][0])
    u.fail["/dev/nvme0n1p3"] = "dirty"
    path, note = hd.mount("/dev/nvme0n1p3", "ntfs", internal=True, run=u)
    ok("Windows' drive left in use (Fast Startup): opened read-only rather than not at all", path == str(win_at) and u.calls[-1][0][-2:] == ["-o", "ro"], u.calls[-2:])
    ok("…saying why, and how to make it writable", "read-only" in note and "Fast Startup" in note and "shut" in note, note)
    u.fail["/dev/nvme0n1p3"], u.state["win"] = "auth", False
    n_before = len(u.calls)
    path, note = hd.mount("/dev/nvme0n1p3", "ntfs", internal=True, run=u)
    ok("a refused password isn't retried read-only, and says so", path == "" and "administrator" in note and len(u.calls) == n_before + 1, (note, u.calls[n_before:]))
    u.fail.clear()

    # remembered for sign-in
    prefs = home / "data/huginn/files.json"
    prefs.parent.mkdir(parents=True, exist_ok=True)
    prefs.write_text(json.dumps({"grid": False, "pins": ["/x"]}))
    hd.keep(prefs, "GAMES-1", True)
    hd.keep(prefs, "VAULT-NTFS", True)
    hd.keep(prefs, "GAMES-1", True)
    ok("kept drives sit in Files' own settings, once each, the rest left alone", hd.kept(prefs) == ["VAULT-NTFS", "GAMES-1"]
       and json.loads(prefs.read_text())["pins"] == ["/x"] and json.loads(prefs.read_text())["grid"] is False, prefs.read_text())
    u = Udisks()
    opened = hd.reopen_kept(prefs, run=u)
    ok("at sign-in: the games SSD opens again, with no prompt", ("GAMES-1", str(games_at)) in opened and u.state["games"]
       and all("--no-user-interaction" in c[0] for c in u.calls if c[0][:2] == ["udisksctl", "mount"]), (opened, u.calls))
    ok("…an encrypted one that's locked waits for its password in Files", not any("unlock" in c[0] for c in u.calls) and not any(o[0] == "VAULT-NTFS" for o in opened), opened)
    hd.keep(prefs, "GAMES-1", False)
    ok("forgotten: no longer opened", hd.kept(prefs) == ["VAULT-NTFS"])
    ok("nothing kept: nothing run", hd.reopen_kept(home / "none.json", run=lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran"))) == [])
    src = (KIT / "apps/huginn_sessiond.py").read_text()
    ok("the session opens them a second after sign-in, before Steam starts", "QTimer.singleShot(1000, self.open_kept_drives)" in src and "hdrives.reopen_kept(prefs)" in src)
    rule = (KIT / "config/overlay/etc/polkit-1/rules.d/50-huginn-drives.rules").read_text()
    ok("polkit: an administrator at this computer opens internal drives without a password; the encryption key still needed",
       "filesystem-mount-system" in rule and "encrypted-unlock-system" in rule and 'subject.isInGroup("sudo")' in rule and "subject.local && subject.active" in rule)

    # ================================================================================ Files, the app
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication(sys.argv[:1])
    import huginn_app as ha  # noqa: E402

    def spin(cond, secs=5):
        end = time.time() + secs
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        return cond()

    f = ha.Files(home, persist=True)
    said, failed = [], []
    f.said.connect(said.append)
    f.failed.connect(failed.append)
    u = Udisks()
    f._sh = u
    f.refreshDrives()
    ok("Files: plugged-in drives in the island as before, the ones inside the computer in the places",
       [d["name"] for d in f.drives] == ["STICK"] and [d["name"] for d in f.internalDrives] == ["Windows", "Games", "500 GB BitLocker Drive"], (f.drives, f.internalDrives))
    f.openDrive("/dev/sda1")
    ok("opening the games SSD goes there", f.path == str(games_at) and not failed, (f.path, failed))
    ok("…and remembers it for sign-in", hd.kept(f._prefs_file) == ["VAULT-NTFS", "GAMES-1"], hd.kept(f._prefs_file))
    u.fail["/dev/nvme0n1p3"] = "dirty"
    f.openDrive("/dev/nvme0n1p3")
    ok("Windows' drive in use: opened read-only, and Files says why", f.path == str(win_at) and said and "Fast Startup" in said[-1], (f.path, said))
    u.fail.clear()
    ok("BitLocker: a wrong password says so", f.unlock("/dev/sdb1", "nope") == "That password or recovery key didn't open it.")
    ok("…an empty one asks for the password or recovery key", f.unlock("/dev/sdb1", "") == "Type the drive's password or recovery key.")
    key = " 123456-123456-123456-123456-123456-123456-123456-123456 "
    ok("…the recovery key opens it (spaces round it trimmed), and Files goes in", f.unlock("/dev/sdb1", key) == "" and f.path == str(vault_at), f.path)
    unl = [c for c in u.calls if c[0][:2] == ["udisksctl", "unlock"]]
    ok("…given to udisks on its input, never on a command line", unl[-1][1] == key.strip() and not any(key.strip() in " ".join(c[0]) for c in u.calls), unl[-1])
    ok("…and the drive inside it is remembered, by its own identity", "VAULT-NTFS" in hd.kept(f._prefs_file))
    f.closeDrive("/dev/sda1")
    ok("Close: the games SSD unmounted and forgotten for sign-in", spin(lambda: not f._busy and not u.state["games"]) and "GAMES-1" not in hd.kept(f._prefs_file)
       and any("is closed" in s for s in said), (said[-2:], u.state))
    f.closeDrive("/dev/mapper/bitlk-1")
    ok("…the BitLocker drive closed and locked again", spin(lambda: not f._busy and not u.state["vault"]), u.state)
    f.refreshDrives()
    ok("…and shows locked once more", next(d for d in f.internalDrives if d["dev"] == "/dev/sdb1")["locked"], f.internalDrives)

    # ================================================================================ the clock beside Windows
    import huginn_install_engine as eng  # noqa: E402
    inst = eng.Engine.__new__(eng.Engine)
    inst.t = home / "target"
    (inst.t / "etc").mkdir(parents=True)
    for plan, want in (({"mode": "shrink", "shrinkPart": "/dev/nvme0n1p3"}, True), ({"mode": "erase", "windowsStays": True}, True),
                       ({"mode": "free", "windows": {"part": "/dev/sda3"}}, True), ({"mode": "erase"}, False), ({"mode": "free"}, False)):
        inst.p = plan
        inst.clock()
        adj = inst.t / "etc/adjtime"
        ok(f"installer, {plan}: the clock in {'local time' if want else 'UTC'}", (adj.is_file() and adj.read_text().splitlines()[2] == "LOCAL") == want,
           adj.read_text() if adj.exists() else "(none)")
    src = (KIT / "apps/huginn_install_engine.py").read_text()
    ok("…set in the installer's settings step", "        self.clock()\n" in src)

    ran = []
    inst.p = {"mode": "erase", "windowsStays": True, "firmware": "bios", "disk": "/dev/sda"}
    inst.medium, inst.version, inst.dev = home / "medium", "7.0.0-44-generic", {"rootfs": "/dev/sda2"}
    inst.step, inst.log = (lambda *a: None), (lambda *a: None)
    inst.run = lambda cmd, **k: ran.append(cmd) or ""
    inst.bootloader()
    grub = (inst.t / "etc/default/grub").read_text()
    ok("Windows on another disk: the boot menu shows and looks for it", "GRUB_DISABLE_OS_PROBER=false" in grub and "GRUB_TIMEOUT_STYLE=menu" in grub, grub)
    (inst.t / "etc/default/grub").unlink()
    inst.p = {"mode": "erase", "firmware": "bios", "disk": "/dev/sda"}
    inst.bootloader()
    grub = (inst.t / "etc/default/grub").read_text()
    ok("…alone on the computer: straight in, the menu a key away and shown after a failed start (A2-F5)", "GRUB_DISABLE_OS_PROBER=true" in grub and "GRUB_TIMEOUT=2" in grub and "GRUB_TIMEOUT_STYLE=hidden" in grub and "GRUB_RECORDFAIL_TIMEOUT=10" in grub, grub)
    ok("the Installer tells the engine Windows stays (it looked at every disk)", 'p["windowsStays"] = self._windows_here()' in (KIT / "apps/huginn_installer.py").read_text())

    import huginn_settings as hs  # noqa: E402
    calls = []

    def fake_run(argv, stdin=None, timeout=25):
        calls.append(argv)
        if argv[:2] == ["timedatectl", "show"]:
            return 0, "Timezone=America/Chicago\nLocalRTC=no\nNTP=yes\nNTPSynchronized=yes\nCanNTP=yes\n", ""
        if argv[0] == "lsblk":
            return 0, json.dumps({"blockdevices": pc()}), ""
        return 0, "", ""
    hs.RUN, hs.HAVE = fake_run, (lambda name: "/usr/bin/" + name)
    t = hs.load_time()
    ok("Settings › Date & Time: Windows found on this computer, the clock in UTC", t["windows"] is True and t["localRtc"] is False, t)
    hs.RUN = lambda argv, stdin=None, timeout=25: (0, json.dumps({"blockdevices": luks_root}), "") if argv[0] == "lsblk" else (0, "LocalRTC=no\n", "")
    ok("…no Windows: the switch stays hidden", hs.load_time()["windows"] is False)
    hs.RUN = lambda argv, stdin=None, timeout=25: (0, json.dumps({"blockdevices": luks_root}), "") if argv[0] == "lsblk" else (0, "LocalRTC=yes\n", "")
    ok("…already in local time: shown, so it can be put back", hs.load_time()["windows"] is True and hs.load_time()["localRtc"] is True)
    hs.RUN = fake_run
    s = hs.SystemSettings(demo=False)
    s.setLocalRtc(True)
    ok("turning it on asks timedatectl, in local time", spin(lambda: ["timedatectl", "set-local-rtc", "1"] in calls), calls[-3:])
    s.setLocalRtc(False)
    ok("…and back to UTC", spin(lambda: ["timedatectl", "set-local-rtc", "0"] in calls), calls[-3:])
    qml = (KIT / "apps/qml/SetTime.qml").read_text()
    ok("the switch is on the page, shown only beside Windows", 'objectName: "localRtc"' in qml and "visible: pg.t.windows === true" in qml and "Backend.setLocalRtc(v)" in qml)

    # ================================================================================ the image
    lists = "\n".join(line.split("#")[0].strip() for f_ in (KIT / "config/package-lists").glob("*.list") for line in f_.read_text().splitlines())
    words = set(lists.split())
    ok("Steam's controller rules in the image (only a recommend before)", "steam-devices" in words)
    ok("a keyring for Mail, sync, Git and apps, unlocked at sign-in", {"gnome-keyring", "libpam-gnome-keyring"} <= words
       and "pam_gnome_keyring.so" in (KIT / "config/overlay/etc/pam.d/huginn-signin").read_text())
    ok("…and nothing taking it out again", "gnome-keyring" not in (KIT / "config/not-wanted.list").read_text())
    sess = (KIT / "config/overlay/usr/libexec/huginn-desktop-session").read_text()
    ok("Chromium and Electron apps (Discord, VS Code) find the keyring: the desktop is Huginn, then GNOME",
       "export XDG_CURRENT_DESKTOP=Huginn:GNOME\n" in sess and "DesktopNames=Huginn;GNOME" in (KIT / "config/overlay/usr/share/wayland-sessions/huginn.desktop").read_text())
    ok("…Huginn's own pieces still go by its first name (autostart, the portal)", '"Huginn" not in os.environ.get("XDG_CURRENT_DESKTOP", "")' in (KIT / "apps/huginn_autostart.py").read_text()
       and (KIT / "config/overlay/usr/share/xdg-desktop-portal/huginn-portals.conf").is_file())

    # ================================================================================ the window
    import subprocess
    proc = subprocess.run([sys.executable, __file__, str(KIT), "ui", str(home)], capture_output=True, text=True, timeout=120)
    print(proc.stdout.rstrip())
    if proc.returncode:
        print(proc.stderr[-2000:])
    got = [line for line in proc.stdout.splitlines() if line.startswith(("ok  ", "FAIL"))]
    ok_n += sum(1 for line in got if line.startswith("ok  "))
    bad_n += sum(1 for line in got if line.startswith("FAIL")) + (0 if any("with no QML errors" in line for line in got) else 1)

    print(f"\n{ok_n} passed, {bad_n} failed")
    sys.exit(1 if bad_n else 0)

# ------------------------------------------------------------------------------------ the window (a second process)
ok_n = bad_n = 0
import huginn_app as ha  # noqa: E402
from PySide6.QtCore import QPointF, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
qml_bad = []
qInstallMessageHandler(lambda kind, ctx, msg: qml_bad.append(msg) if ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg) and "qml" in msg.lower() else None)


def items(item):
    for k in item.childItems():
        yield k
        yield from items(k)


def ui(engine):
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        u = Udisks()
        be._sh = u
        be.refreshDrives()
        QGuiApplication.processEvents()
        rows = [k for k in items(root.contentItem()) if k.objectName() == "inside"]
        ok("the window: three drives inside the computer beside the places", len(rows) == 3 and all(r.isVisible() for r in rows), len(rows))
        island = next(k for k in items(root.contentItem()) if k.objectName() == "places")    # the places sidebar
        ok("…down the sidebar, names and all, beside the folder", fits(root, island) and root.property("railSlim") is False, where(root, island))
        doing = next(k for k in items(root.contentItem()) if k.objectName() == "doing")
        ok("…and no empty island under the folder for them (nothing selected, copied or running)", not doing.isVisible())
        QTimer.singleShot(600, lambda: wide(root, island))
    except Exception:
        import traceback
        traceback.print_exc()
        ok("the window", False)
        QGuiApplication.instance().quit()


def fits(root, island) -> bool:
    """The sidebar inside the window, left of the folder's pane."""
    at = island.mapToScene(QPointF(0, 0))
    return at.x() >= 0 and at.x() + island.width() <= root.property("paneX") <= root.width()


def where(root, island) -> tuple:
    return (island.mapToScene(QPointF(0, 0)).x(), island.width(), root.property("paneX"), root.width())


def wide(root, island):
    try:
        root.grabWindow().save(str(home / "files-drives.png"))
        root.setWidth(620)
        QTimer.singleShot(600, lambda: done(root, island))
    except Exception:
        import traceback
        traceback.print_exc()
        ok("the window", False)
        QGuiApplication.instance().quit()


def done(root, island):
    try:
        rows = [k for k in items(root.contentItem()) if k.objectName() == "inside"]
        ok("…in a narrow window, the sidebar goes to icons and still fits, drives and all", fits(root, island) and root.property("railSlim") is True
           and len(rows) == 3 and all(r.isVisible() for r in rows), where(root, island))
        root.grabWindow().save(str(home / "files-drives-wide.png"))
        ok("…drawn (pictures for a look)", (home / "files-drives.png").stat().st_size > 1000 and (home / "files-drives-wide.png").stat().st_size > 1000)
        ok("…with no QML errors", not qml_bad, qml_bad[:3])
    except Exception:
        import traceback
        traceback.print_exc()
        ok("the window", False)
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: ui(self))


ha.QQmlApplicationEngine = Engine
os.environ["HUGINN_SHOT_DELAY"] = "30000"                  # (the checks quit it; the shot's own timer would first)
sys.argv = ["huginn_app.py", "files", str(home), "--shot", str(home / "unused.png")]
try:
    ha.main()
except SystemExit:
    pass
sys.exit(1 if bad_n or not ok_n else 0)
