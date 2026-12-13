#!/usr/bin/env python3
"""Moving to the next Ubuntu, for real: a throwaway copy of the built image (an overlay over the build's chroot) is
moved by apps/huginn_release.py exactly as a computer would be, against Ubuntu's real archive. stage() fetches the
new release's lists and every package beside the system and checks the move; move() switches the sources, runs apt's
full upgrade and puts Huginn OS's own files in place again. Only what a chroot can't do stands in: restore points (no
btrfs here) and the start-up picture. Then the moved system is looked at: apt and dpkg have nothing broken or half
done and nothing left to upgrade, the new kernel, Qt and Python are in, the compositor's libraries all resolve,
Huginn's Python apps import their Qt, its files are all in place, and its identity says the new release.

Needs root, the network (Ubuntu's archive, through the proxy if HTTPS_PROXY is set), about 2 GB of memory for the
packages (they're kept in /dev/shm) and 6 GB of disk. About 25 minutes.
Usage: ubuntu_move_check.py <kit> <chroot> <release>[=<version>] [--keep] [--qt-first] [--stage-only]
  <release>   the release to move to (stonking); with =<version> (stonking=26.10) when the tree doesn't list it yet:
              the check's copy of the tree lists it (whether the real list should is what the check is for)
  --keep      leave the moved copy mounted at /var/tmp/ubuntu-move-check/root (to build Huginn's Qt parts for its
              Qt there, or to look around); `ubuntu_move_check.py --clean` takes it away
  --qt-first  move before the tree carries Huginn's Qt parts for the new release's Qt (that's how they get built)
  --stage-only  get the move ready (everything fetched and checked) but don't make it: 3 GB of disk is enough
              (stage's own room check, which counts every file the move would write, is set aside, and said so)"""
import os, re, shutil, subprocess, sys, time
from pathlib import Path

W = Path("/var/tmp/ubuntu-move-check")
SHM = Path("/dev/shm/ubuntu-move-check")


def sh(*argv, check=True):
    r = subprocess.run(argv, capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"{' '.join(argv)}: {r.stderr.strip() or r.stdout.strip()}")
    return r


def clean():
    for m in ("root/var/lib/huginn-os-update/release/cache", "root/run", "root/dev", "root/sys", "root/proc", "root"):
        if (W / m).is_dir() and subprocess.run(["mountpoint", "-q", str(W / m)]).returncode == 0:
            if subprocess.run(["umount", "-R", str(W / m)], capture_output=True).returncode:
                subprocess.run(["umount", "-R", "-l", str(W / m)], capture_output=True)
    shutil.rmtree(W, ignore_errors=True)
    shutil.rmtree(SHM, ignore_errors=True)


if sys.argv[1:2] == ["--clean"]:
    clean()
    sys.exit(0)
if len(sys.argv) < 4 or os.geteuid() != 0:
    sys.exit(__doc__)
KIT, CHROOT, (TO, _, TO_VERSION) = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3].partition("=")
KEEP, QT_FIRST, STAGE_ONLY = "--keep" in sys.argv, "--qt-first" in sys.argv, "--stage-only" in sys.argv
clean()
root = W / "root"
for d in ("upper", "work", "root"):
    (W / d).mkdir(parents=True)
sh("mount", "-t", "overlay", "overlay", "-o", f"lowerdir={CHROOT},upperdir={W}/upper,workdir={W}/work", str(root))
sh("mount", "-t", "proc", "proc", str(root / "proc"))
sh("mount", "--rbind", "/sys", str(root / "sys"))
sh("mount", "--rbind", "/dev", str(root / "dev"))
sh("mount", "-t", "tmpfs", "tmpfs", str(root / "run"))
stage_dir = root / "var/lib/huginn-os-update/release"
(stage_dir / "cache").mkdir(parents=True)
SHM.mkdir(parents=True)
sh("mount", "--bind", str(SHM), str(stage_dir / "cache"))           # (the packages in memory: the disk has room for the move, not both)
proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
if proxy:                                                           # as the build does behind a proxy (build.local.conf)
    ca = Path("/root/.ccr/ca-bundle.crt")
    conf = f'Acquire::https::Proxy "{proxy}";\nAcquire::http::Proxy "{proxy}";\n'
    if ca.is_file():
        shutil.copy(ca, root / "usr/local/share/huginn-check-ca.crt")
        conf += 'Acquire::https::CaInfo "/usr/local/share/huginn-check-ca.crt";\n'
    (root / "etc/apt/apt.conf.d/89huginn-check-proxy").write_text(conf)
tree = root / "var/tmp/huginn-check-tree"                         # (inside the copy, but not where the move tidies away)
sh("rsync", "-a", "--exclude", ".git", "--exclude", "out", "--exclude", "work", "--exclude", "target", "--exclude", "__pycache__", "--exclude", "vendor",
   "--exclude", ".ruff_cache", f"{KIT}/", f"{tree}/")
listed = tree / "config/overlay/usr/share/huginn-os/ubuntu-releases"
if TO not in listed.read_text().split():
    if not TO_VERSION:
        sys.exit(f"{TO} isn't in the tree's ubuntu-releases: give its version ({TO}=26.10, say)")
    with open(listed, "a") as fh:
        fh.write(f"{TO} {TO_VERSION}   # (added by ubuntu_move_check.py to its copy)\n")
(root / "tmp").mkdir(exist_ok=True)
os.environ["TMPDIR"] = str(root / "tmp")                           # (Huginn's look is made there, inside the copy)
sys.path[:0] = [str(tree / "apps")]
import huginn_osupdate as osu                                       # noqa: E402
import huginn_release as rel                                        # noqa: E402

prefix = str(root)


def inside(argv):
    return [a[len(prefix):] or "/" if isinstance(a, str) and a.startswith(prefix + "/") else a for a in argv]


def runner(argv, timeout=1800, env=None):
    try:
        r = subprocess.run(["chroot", prefix, "env", "LC_ALL=C.UTF-8"] + [f"{k}={v}" for k, v in (env or {}).items()] + inside(argv),
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, f"{argv[0]} took too long"


def streamer(argv, on_line, env=None):
    return rel.stream(["chroot", prefix, "env"] + [f"{k}={v}" for k, v in (env or {}).items()] + inside(argv), on_line)


class Points:                                                       # (no btrfs in here: what the move asks of restore points, noted)
    calls = []
    def available(self): return True
    def create(self, reason): self.calls.append(("create", reason)); return 1
    def undo(self, n): self.calls.append(("undo", n))
    def forget(self, n): self.calls.append(("forget", n))


ok_n = bad_n = 0


def check(what, cond, extra=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1
        print("ok  ", what, flush=True)
    else:
        bad_n += 1
        print("FAIL", what, extra, flush=True)


t0 = time.time()
sha = ""
mirror = KIT.parent / "huginnos"
if (mirror / ".git").is_dir():
    sha = sh("git", "-C", str(mirror), "rev-parse", "HEAD", check=False).stdout.strip()
before = runner(["dpkg-query", "-W", "-f", "${Package} ${Version}\n", "libqt6core6t64", "python3", "linux-generic", "libc6"])[1]
print("before:", " · ".join(before.split("\n")), flush=True)
try:
    sources_before = {str(f.relative_to(root)): f.read_bytes() for f in (root / "etc/apt").rglob("*") if f.is_file()}
    lists_before = sorted(f.name for f in (root / "var/lib/apt/lists").glob("*"))
    if STAGE_ONLY:
        print("   (stage-only: the room check is set aside; the packages go to memory and nothing is moved)", flush=True)
    staged = rel.stage(root, runner=runner, kit=tree, forced=TO, sha=sha, qt_first=QT_FIRST, room=(1 << 50) if STAGE_ONLY else None, log=lambda t: print("  ", t, flush=True))
except rel.Problem as why:
    check("the move is made ready", False, str(why))
    staged = {}
if staged:
    check(f"the move to Ubuntu {staged['version']} is made ready: {staged['upgrade']} upgraded, {staged['new']} new, {len(staged['remove'])} taken away, "
          f"{staged['download'] / 1e9:.1f} GB fetched in {time.time() - t0:.0f} s", True)
    check("…with nothing Sunna OS lists taken away", not set(staged["remove"]) & set(osu.listed_packages(tree)), staged["remove"])
    check(f"…Sunna's Qt parts there for its Qt {staged['qt']}" + (" (not asked: --qt-first)" if QT_FIRST else ""), QT_FIRST or bool(osu.qt_parts_for(tree, staged["qt"])[0]))
    check(f"…room counted for every file it writes ({staged['written'] / 1e9:.1f} GB), not just what the system grows by ({staged['grows'] / 1e9:.1f} GB)", staged["written"] > staged["grows"] > 0)
    debs = list((stage_dir / "cache/archives").glob("*.deb"))
    check(f"…every package fetched ({len(debs)} files, {sum(f.stat().st_size for f in debs) / 1e9:.1f} GB)", len(debs) >= staged["upgrade"] + staged["new"] - 5)
    check("…and the system's own sources and lists untouched", sources_before == {str(f.relative_to(root)): f.read_bytes() for f in (root / "etc/apt").rglob("*") if f.is_file()}
          and lists_before == sorted(f.name for f in (root / "var/lib/apt/lists").glob("*")))
if staged and not STAGE_ONLY:
    t1 = time.time()
    done = rel.move(root, runner=runner, streamer=streamer, points=Points(), log=lambda t: print("  ", t, flush=True), real=False)
    check(f"the move itself ({time.time() - t1:.0f} s): a restore point first, then apt's full upgrade, no going back", done.get("moved") and Points.calls[:1] == [("create", f"Before Ubuntu {staged['version']}")]
          and ("undo", 1) not in Points.calls, done)
    src = rel.ubuntu_sources(root)
    check("the sources are the new release's", src["release"] == TO, src)
    osr = (root / "etc/os-release").read_text()
    check("Sunna OS's identity, for the new release, in a file of its own", not (root / "etc/os-release").is_symlink() and "ID=huginn-os" in osr and f"VERSION_CODENAME={TO}" in osr, osr)
    code, text = runner(["apt-get", "check"])
    check("apt: nothing broken", code == 0, text[-300:])
    code, text = runner(["dpkg", "--audit"])
    check("dpkg: nothing half-installed or half-configured", code == 0 and not text.strip(), text[-400:])
    code, text = runner(["dpkg-query", "-W", "-f", "${db:Status-Abbrev} ${Package}\n"])
    odd = [ln for ln in text.splitlines() if ln[:2] not in ("ii", "rc")]
    check("every package installed and set up (ii)", code == 0 and not odd, odd[:8])
    code, text = runner(["apt-get", "-s", "-o", "APT::Get::Always-Include-Phased-Updates=true", "full-upgrade"])
    left = re.search(r"(\d+) upgraded, (\d+) newly installed, (\d+) to remove and (\d+) not upgraded", text)
    check("nothing left to upgrade from the new release", left and left.group(1) == "0" and left.group(4) == "0", left.group(0) if left else text[-300:])
    after = runner(["dpkg-query", "-W", "-f", "${Package} ${Version}\n", "libqt6core6t64", "python3", "linux-generic", "libc6"])[1]
    print("after: ", " · ".join(after.split("\n")), flush=True)
    check("the new Qt, Python, C library and kernel are in", after != before and staged["qt"] and f"libqt6core6t64 {staged['qt']}" in after)
    kernels = sorted(p.name for p in (root / "boot").glob("vmlinuz-*"))
    check("…the new kernel with its start-up files", len(kernels) >= 2 and all((root / "boot" / k.replace("vmlinuz", "initrd.img")).exists() for k in kernels[-1:]), kernels)
    code, text = runner(["ldd", "/usr/bin/huginn-compositor"])
    check("the compositor's libraries all resolve", code == 0 and "not found" not in text, text[-400:])
    code, text = runner(["python3", "-c", "import PySide6.QtCore as c, PySide6.QtQuick, PySide6.QtWebEngineWidgets, PySide6.QtMultimedia; print(c.qVersion())"])
    check("Sunna's apps' Qt imports (QtQuick, WebEngine, Multimedia)", code == 0 and text.strip().endswith(staged["qt"]), text[-300:])
    p = osu.plan(tree, root, None)
    check("Sunna OS's own files are all in place", not [w for w in p["write"] if not w.startswith(osu.YOURS)], sorted(p["write"])[:8])
    check("the restore point stays named for the release", Points.calls[0] == ("create", f"Before Ubuntu {staged['version']}"))
    check("the move's fetched files are gone", not (stage_dir / "sources.list.d").exists() and not (stage_dir / "lists").exists())
print(f"{ok_n} passed, {bad_n} failed ({time.time() - t0:.0f} s)")
if KEEP:
    print(f"The moved copy stays at {root} (ubuntu_move_check.py --clean takes it away).")
else:
    clean()
sys.exit(1 if bad_n else 0)
