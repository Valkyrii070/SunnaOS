"""The whole-OS audit's findings (2026-12-05): the build's inputs pinned, the shipped apt sources, the live system and
the installer, the overlay's units and rules, the session's resilience, notification history, restore points, the
portal, Game Mode's debugging port and the shell's accessibility.
    python3 capstone_round1_test.py <kit root>"""
import json, os, re, shutil, stat, subprocess, sys, tempfile
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
home = tempfile.mkdtemp(prefix="captry-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_STATE_HOME=home + "/.local/state",
                  XDG_CONFIG_HOME=home + "/.config", XDG_RUNTIME_DIR=tempfile.mkdtemp(prefix="caprun-"))
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path
KIT = Path(ROOT).resolve()

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


def text(rel):
    return (KIT / rel).read_text(encoding="utf-8")


# ============================================================================================ A1: what the build fetches
conf = text("config/build.conf")
build = text("scripts/build.sh")
for name in ("BROWSER_COMMIT", "WHISPER_COMMIT"):
    m = re.search(rf'^{name}="([0-9a-f]+)"', conf, re.M)
    check(f"{name} is a full commit id (A1-C1, A1-H1)", m and len(m.group(1)) == 40, m and m.group(1))
check("both are fetched by id and checked", build.count("fetch_commit \"$") == 2 and 'rev-parse HEAD)" == "$commit"' in build)
check("no clone by a tag or a branch head any more", "--branch \"$tag\"" not in build and "git clone -q --depth 1 \"${BROWSER_REPO" not in build)
check("a vendored browser that isn't the pinned commit stops a build", "not BROWSER_COMMIT" in build)
check("the fallback mirror is HTTPS (A1-M1)", 'MIRROR="https://archive.ubuntu.com/ubuntu"' in conf)
check("optional parts that fail stop the build unless ALLOW_DEGRADED=1 (A1-M2)", build.count('missing "') >= 6 and 'ALLOW_DEGRADED="${ALLOW_DEGRADED:-0}"' in build)
check("build.local.conf is said out loud and can't redirect code alone (A1-M3)", "Using config/build.local.conf" in build and "HUGINN_BUILD_LOCAL" in build)
check("the checksum is signed when there's a key (A1-M4)", "--detach-sign" in build and "SIGN_KEY" in build)
check("the bootstrap tarball is written whole and checked (A1-L2)", '"$BOOTSTRAP_TAR.part"' in build and "BOOTSTRAP_TAR.sha256" in build)
hook = text("config/hooks/30-translate.sh")
lock = [ln for ln in hook.splitlines() if re.match(r"^[A-Za-z0-9_.-]+==", ln)]
check("Translate's packages are pinned with their SHA-256s (A1-C2)", len(lock) > 30 and all(re.search(r"==\S+ --hash=sha256:[0-9a-f]{64}$", ln) for ln in lock),
      [ln for ln in lock if not re.search(r"--hash=sha256:[0-9a-f]{64}$", ln)][:3])
check("…and installed only as pinned", len(re.findall(r"pip install [^\n]*--require-hashes", hook)) == 2 and "--no-deps" in hook)
import huginn_first_start as fs
check("first start's FFmpeg is pinned by SHA-256 (A2-F3)", re.fullmatch(r"[0-9a-f]{64}", fs.FFMPEG_SHA256) and fs.FFMPEG.endswith(".tar.xz"))

# ============================================================================================ A1-H2: the shipped apt
import huginn_release as rel
root = Path(home) / "sysroot"
(root / "etc/apt/sources.list.d").mkdir(parents=True)
(root / "etc/apt/apt.conf.d").mkdir(parents=True)
(root / "etc/apt/sources.list.d/ubuntu.sources").write_text(
    "Types: deb\nURIs: https://snapshot.ubuntu.com/ubuntu/20261101T000000Z\nSuites: resolute resolute-updates resolute-security\n"
    "Components: main restricted universe multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n")
(root / "etc/apt/apt.conf.d/90huginn").write_text('APT::Install-Recommends "false";\nAcquire::Check-Valid-Until "false";\n')
check("an installed system named the build's snapshot: pointed at the live archive", rel.live_sources(root))
src = (root / "etc/apt/sources.list.d/ubuntu.sources").read_text()
check("…the archive with -updates, and the security archive", "snapshot" not in src and f"URIs: {rel.ARCHIVE}" in src and f"URIs: {rel.SECURITY}" in src
      and "Suites: resolute-security" in src and "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg" in src, src)
apt = (root / "etc/apt/apt.conf.d/90huginn").read_text()
check("…and stale package lists refused again", "Check-Valid-Until" not in apt and "Install-Recommends" in apt, apt)
check("…once: a second look changes nothing", not rel.live_sources(root))
check("the build does it at cleanup and stops if a snapshot address is left", "r.live_sources(\"/\")" in build and "still names the build snapshot" in build)
check("the installer and the updater do it too", "huginn_release.live_sources(t)" in text("apps/huginn_install_engine.py")
      and "huginn_release.live_sources(root)" in text("apps/huginn_osupdate.py"))

# ============================================================================================ A2/A3: live system, installer, overlay
import huginn_install_engine as eng
check("no account may be called huginn (the live session's name) (A3-H1)", not eng.good_username("huginn") and eng.good_username("astrid"))
for bad in ("../x", "a/b", "..", "", "a\nb", "x" * 80):
    check(f"a Windows account name that can't go in root's paths is refused ({bad[:6]!r}) (A2-F7)", not eng.windows_name_ok(bad))
check("…a real one is fine", eng.windows_name_ok("Astrid Berg"))
check("the plan says so", "That Windows account's name can't be used." in eng.check_plan({"mode": "erase", "windows": {"part": "/dev/sda3", "user": "../root", "folders": ["documents"]}}))
check("the live sign-in unit doesn't stay on an installed system (A2-F8)", any("huginn-live-session.service" in x for x in eng.LIVE_ONLY)
      and "usr/libexec/huginn-live-session" in eng.LIVE_ONLY)
unit = text("config/overlay/etc/systemd/system/huginn-live-session.service")
check("…and runs only from the live medium", "ConditionPathExists=|/cdrom/casper" in unit)
live = text("config/overlay/etc/polkit-1/rules.d/49-huginn-live-installer.rules")
check("the live polkit rule lists the kinds of action it answers (A2-F1)", "LIVE_OK" in live and "org.huginn." in live and "boot=casper" in live)
gm = text("config/overlay/etc/polkit-1/rules.d/50-huginn-gamemode.rules")
check("GameMode's helpers for administrators only (A3-M1)", 'isInGroup("sudo")' in gm and "polkit.Result.NO" in gm)
import huginn_snapshots as snap
args = snap.kernel_args("BOOT_IMAGE=/vmlinuz root=UUID=x ro quiet splash init=/bin/sh foo=\"$(x)\" rootflags=subvol=@ single")
check("restore entries carry plain kernel words only (A2-F9)", "init=" not in args and "$(" not in args and "single" not in args and "quiet splash" in args
      and args.endswith("rootflags=subvol=@"), args)
for name in ("huginn-file-versions", "huginn-os-update", "huginn-os-update-apply", "huginn-os-move", "huginn-undo-finish", "huginn-first-start"):
    check(f"{name} runs narrowed (A3-M2)", "PrivateTmp=yes" in text(f"config/overlay/etc/systemd/system/{name}.service"))
apply_unit = text("config/overlay/etc/systemd/system/huginn-os-update-apply.service")
check("a failed update apply shows, with an hour to finish (A3-M6)", "ExecStart=-" not in apply_unit and "TimeoutStartSec=1h" in apply_unit)
first = text("config/overlay/etc/systemd/system/huginn-first-start.service")
check("first start: narrowed, and stops after five crashes of its own (A2-F6)", "ProtectKernelTunables=yes" in first and "first-start.crashes" in text("apps/huginn_first_start.py"))
r = subprocess.run([sys.executable, str(KIT / "apps/huginn_osupdate.py"), "record", "/tmp/x", "/tmp/y"], capture_output=True, text=True,
                   env=dict(os.environ, PKEXEC_UID="1000"))
check("the build's own verbs refuse pkexec (A3-L12)", r.returncode == 77, (r.returncode, r.stderr[-200:]))
helper = text("config/overlay/usr/libexec/huginn-system-settings")
check("the firewall lets Sunna's own features through when it's turned on (A3-M4)", "firewall)" in helper and "1714:1764/udp" in helper and "3389/tcp" in helper)
check("…and the installer turns it on unless asked not to", 'sf.get("firewall", True) is not False' in text("apps/huginn_install_engine.py"))
iso = text("scripts/iso-boot.sh")
check("the ISO carries every file's sum (A2-F2)", "md5sum.txt" in iso and "xargs -0 md5sum" in iso)
check("…and casper checks it again", "ln -sf /dev/null /etc/systemd/system/casper-md5check.service" not in text("config/hooks/41-boot-and-sign-in.sh"))
check("every policy names one address (A3-P1)", all("Valkyrii070/SunnaOS<" in p.read_text() for p in (KIT / "config/overlay/usr/share/polkit-1/actions").glob("*.policy")))
check("the piped bootstrap can't be pointed elsewhere (A1-L1)", "[ ! -t 0 ]" in text("scripts/switch-to-updates.sh"))

# ============================================================================================ A4: the session and the shell
sess = text("config/overlay/usr/libexec/huginn-session-apps")
check("the session daemon and polkit agent are started again if they crash (A4-H3)", "keep python3 /usr/share/huginn-apps/huginn_sessiond.py" in sess
      and "keep python3 /usr/share/huginn-apps/huginn_polkit.py" in sess)
check("a shell that keeps stopping gets one start with its settings set aside before the session ends (A4-H1)", "shell-settings-set-aside" in sess
      and "shell-errors.log" in sess)
r = subprocess.run(["sh", "-n", str(KIT / "config/overlay/usr/libexec/huginn-session-apps")], capture_output=True, text=True)
check("…and the script still reads", r.returncode == 0, r.stderr)
import huginn_sessiond as sd


class Fake:
    _demo = False
    keeps_history = staticmethod(lambda: True)


Fake._tidy_history = sd.Notifications._tidy_history
f = Fake()
sd.Notifications._remember(f, {"app": "Mail", "summary": "Astrid", "body": "the code is 123456", "time": "09:00", "icon": ""})
check("notification history is yours alone (A4-H2)", stat.S_IMODE(os.stat(sd.HISTORY).st_mode) == 0o600 and stat.S_IMODE(os.stat(sd.HISTORY.parent).st_mode) == 0o700,
      oct(os.stat(sd.HISTORY).st_mode))
sd.Notifications._remember(f, {"app": "Mail", "summary": "Mail", "body": "", "time": "09:01", "icon": "", "private": True})
rows = [json.loads(x) for x in sd.HISTORY.read_text().splitlines()]
check("…one line added per notification (A4-L2)", len(rows) == 2 and rows[1].get("private") is True, rows)
src_sd = text("apps/huginn_sessiond.py")
check("a not-allowed app's notifications aren't kept, and Never keeps only that one came", src_sd.index('if mine.get("allow") is False') < src_sd.index("self._remember(dict(item")
      and 'body="", private=True' in src_sd)
check("the shell's scan of running apps is off its own thread (A4-M3)", "threading.Thread(target=scan" in text("shell/huginn_shell.py"))
for qml in ("Launcher", "TodayIslands", "Widgets", "DesktopIcons"):
    check(f"{qml}'s tiles are named to assistive technology and reachable by keyboard (A4-M2)",
          text(f"shell/qml/{qml}.qml").count("Accessible.name") >= 1 and "activeFocusOnTab: true" in text(f"shell/qml/{qml}.qml"))
check("the debug dump isn't a guessable /tmp file (A4-P1)", "/tmp/huginn-shell-stacks.txt" not in text("shell/huginn_shell.py"))

# ============================================================================================ A5: OS services
undo = text("config/overlay/usr/share/initramfs-tools/scripts/local-premount/huginn-undo")
check("going back makes the copy before moving the system aside (A5-M1)", undo.index("@going-back-$STAMP\" >/dev/null") < undo.index('mv "$TOP/@" "$TOP/@before-undo-$STAMP"'))
check("…and a start that finds no system subvolume puts the one left aside back", 'set -- "$TOP"/@before-undo-*' in undo)
r = subprocess.run(["sh", "-n", str(KIT / "config/overlay/usr/share/initramfs-tools/scripts/local-premount/huginn-undo")], capture_output=True, text=True)
check("…and the script still reads", r.returncode == 0, r.stderr)
py = text("apps/huginn_snapshots.py")
check("the same order in Settings' going back", py.index('fresh = top / f"@going-back-{stamp}"') < py.index('os.rename(top / "@", top / f"@before-undo-{stamp}")'))
game = text("config/overlay/usr/libexec/huginn-game-session")
check("Steam's debugging port file goes when Game Mode ends (A5-M3)", "no_debug_port; }" in game)
ai = text("apps/huginn_ai.py")
check("an AI model is checked against Hugging Face's SHA-256, not only its size (A5-L2)", "digest.hexdigest() != sha" in ai and '"oid"' in ai)
check("the AI's runtime folder is private (A5-P2)", "RUNTIME.mkdir(mode=0o700" in ai)

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
