#!/usr/bin/env python3
"""Huginn OS moving to the next Ubuntu (apps/huginn_release.py), on a made-up system in a temp folder, with apt,
dpkg and restore points standing in as tables of answers. Nothing here touches the real system or the network.
(The real thing, against Ubuntu's archive and a copy of the built image: scripts/tests/ubuntu_move_check.sh.)
Usage: ubuntu_move_test.py <kit root>"""
import io, json, os, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = Path(tempfile.mkdtemp(prefix="ubuntu-move-"))
os.environ.update(HOME=str(home), HUGINN_OSUPDATE_TEST="1")
sys.path[:0] = [str(KIT / "apps")]
import huginn_osupdate as osu
import huginn_release as rel

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond: passed += 1
    else:
        failed += 1
        print("FAIL", what, extra)
def problem(fn, *a, **k):
    try:
        fn(*a, **k); return ""
    except rel.Problem as why:
        return str(why)

RELEASES = "resolute 26.04 lts\nstonking 26.10\ntomorrow 27.04\nwhatever 27.10\nyonder 28.04 lts\n"
UBUNTU = """Types: deb
URIs: https://archive.ubuntu.com/ubuntu
Suites: resolute resolute-updates resolute-backports
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: https://security.ubuntu.com/ubuntu
Suites: resolute-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
"""

def make_kit(where: Path, releases: str = RELEASES, qt_extra: str = "6.11.2") -> Path:
    for d in ("apps/qml", "shell/qml", "tokens", "config/package-lists", "config/overlay/usr/bin", "config/overlay/usr/share/huginn-os", "qt", "prebuilt"):
        (where / d).mkdir(parents=True, exist_ok=True)
    (where / "apps/huginn_app.py").write_text("X = 1\n"); (where / "apps/qml/A.qml").write_text("// a\n"); (where / "shell/qml/P.qml").write_text("// p\n")
    shutil.copy(KIT / "tokens/tokens.json", where / "tokens/tokens.json"); shutil.copy(KIT / "tokens/gen_theme.py", where / "tokens/gen_theme.py")
    (where / "config/overlay/usr/bin/huginn-session").write_text("#!/bin/sh\n")
    (where / "config/package-lists/10-base.list").write_text("python3\npython3-pyside6.qtcore  # the apps\nhuginn-thing\nnewly-listed\n")
    (where / rel.TREE_RELEASES).write_text(releases)
    (where / "config/build.conf").write_text('SUITE="resolute"\nDISTRO_NAME="Sunna OS"\nDISTRO_VERSION="0.1"\nDISTRO_ID="huginn-os"\n')
    (where / "qt/theme.cpp").write_text("// theme\n")
    built = where.parent / f"{where.name}-qtbuilt"
    (built / "org/huginn/layershell").mkdir(parents=True, exist_ok=True)
    for name, _rel in osu.QT_PARTS.values():
        (built / name).write_bytes(b"\x7fELF" + name.encode() if name.endswith(".so") else name.encode())
    osu.make_prebuilt_qt(where, built, "6.10.2")
    if qt_extra:
        osu.make_prebuilt_qt(where, built, qt_extra, extra=True)
    return where

def make_root(where: Path) -> Path:
    for d in ("etc/apt/sources.list.d", "var/lib/apt/lists", "usr/share/huginn-os", "usr/bin", "etc/huginn", "usr/lib/x86_64-linux-gnu/qt6/plugins/platformthemes", "var/lib/dpkg"):
        (where / d).mkdir(parents=True, exist_ok=True)
    (where / "etc/apt/sources.list.d/ubuntu.sources").write_text(UBUNTU)
    (where / "etc/apt/sources.list.d/steam.list").write_text("deb [arch=amd64,i386 signed-by=/usr/share/keyrings/steam.gpg] https://repo.steampowered.com/steam/ stable steam\n")
    (where / "etc/apt/sources.list.d/ppa.sources").write_text("Types: deb\nURIs: https://ppa.launchpadcontent.net/x/y/ubuntu\nSuites: resolute\nComponents: main\n")
    (where / rel.RELEASES).write_text(RELEASES)
    (where / "var/lib/apt/lists/archive.ubuntu.com_ubuntu_dists_resolute_InRelease").write_text("resolute lists\n")
    (where / "var/lib/apt/lists/lock").write_text("")
    shutil.copy("/bin/ls", where / "usr/bin/huginn-compositor")     # (a real program: its libraries are read from it)
    (where / "usr/lib/x86_64-linux-gnu/qt6/plugins/platformthemes/libhuginntheme.so").write_bytes(b"\x7fELF")
    (where / "etc/os-release").symlink_to("../usr/lib/os-release")
    (where / "usr/lib/os-release").write_text('NAME="Ubuntu"\nID=ubuntu\nVERSION_CODENAME=resolute\nUBUNTU_CODENAME=resolute\n')
    osu.write_source(where, "astrid/HuginnOS", "huginn-os", "a" * 40, "2026-11-20")
    return where

SIM = """NOTE: This is only a simulation!
Reading package lists...
The following packages will be REMOVED:
  libold1
The following packages have been kept back:
  dbus dbus-bin
The following packages will be upgraded:
  python3 systemd
2 upgraded, 1 newly installed, 1 to remove and 2 not upgraded.
Remv libold1 [1.0-1]
Inst python3 [3.14.3-0ubuntu2] (3.14.7-3 Ubuntu:26.10/stonking [amd64])
Inst systemd [259.9-0ubuntu0.1] (261.3-0ubuntu3 Ubuntu:26.10/stonking [amd64]) [udev:amd64 ]
Inst libnew2 (2.0-1 Ubuntu:26.10/stonking [amd64])
Conf python3 (3.14.7-3 Ubuntu:26.10/stonking [amd64])
"""
SIM_NAMED = SIM.replace("The following packages have been kept back:\n  dbus dbus-bin\n", "").replace("2 not upgraded", "0 not upgraded") \
    + "Inst dbus [1.16-1] (1.17-2 Ubuntu:26.10/stonking [amd64])\nInst dbus-broker (37-5ubuntu5 Ubuntu:26.10/stonking [amd64])\n"

class Fake:
    """apt, dpkg and the rest: what each says, and every call written down."""
    def __init__(self, **over):
        self.calls, self.over = [], over
        self.policy = {"python3": "3.14.7-3", "python3-pyside6.qtcore": "6.11.2-1", "huginn-thing": "1.0", "newly-listed": "2.0", "libc6": "2.44-1",
                       "libqt6core6t64": "6.11.2+dfsg-4ubuntu2"}
        self.policy.update(over.get("policy", {}))
    def __call__(self, argv, timeout=0, env=None):
        self.calls.append(list(argv))
        if argv[0] == "apt-get" and "update" in argv:
            return self.over.get("update", (0, "Hit:1 https://archive.ubuntu.com/ubuntu stonking InRelease\nReading package lists..."))
        if argv[0] == "dpkg-query":
            return 0, "python3 installed\npython3-pyside6.qtcore installed\nhuginn-thing installed\n"
        if argv[0] == "dpkg" and argv[1] == "-S":                 # every library the program needs, from a package named for it
            found = [a for a in argv[2:] if a.startswith("/usr/lib/x86_64-linux-gnu/")]
            return 1, "".join(f"{'libc6' if Path(a).name == 'libc.so.6' else 'pkgfor-' + Path(a).name.split('.so')[0].lower()}:amd64: {a}\n" for a in found) + "dpkg-query: no path found matching pattern /lib/x\n"
        if argv[0] == "apt-get" and "-s" in argv:
            sim = self.over.get("sim", SIM)
            return 0, (SIM_NAMED if "dbus" in argv and sim is SIM else sim)
        if argv[0] == "apt-cache":
            names = [w for w in argv[2:] if not w.startswith("-") and "=" not in w and "::" not in w]
            c = lambda n: self.policy[n] if n in self.policy else ("1.0" if n.startswith("pkgfor-") else "")      # noqa: E731
            return 0, "".join(f"{n}:\n  Installed: (none)\n  Candidate: {c(n) or '(none)'}\n  Version table:\n" for n in names)
        if "--print-uris" in argv:
            return 0, "Need to get 2,144 MB of archives.\nAfter this operation, 959 MB of additional disk space will be used.\n"
        if "--download-only" in argv:
            return self.over.get("download", (0, "Fetched 2,144 MB\nDownload complete and in download only mode"))
        if argv[0] == "plymouth":
            return 0, ""
        if argv[0] in ("dpkg", "apt-get"):
            return 0, ""
        return 0, ""

class FakePoints:
    def __init__(self, available=True, fail=False):
        self.calls, self.av, self.fail = [], available, fail
    def available(self): return self.av
    def create(self, reason):
        if self.fail: raise RuntimeError("btrfs said no")
        self.calls.append(("create", reason)); return 7
    def undo(self, n): self.calls.append(("undo", n))
    def forget(self, n): self.calls.append(("forget", n))

# ------------------------------------------------------------------------------- which release comes next
r = make_root(home / "root1")
ok("the releases list is read, oldest first, with the long-term ones marked", [x["name"] for x in rel.read_releases(r / rel.RELEASES)] == ["resolute", "stonking", "tomorrow", "whatever", "yonder"]
   and rel.read_releases(r / rel.RELEASES)[0]["lts"] and not rel.read_releases(r / rel.RELEASES)[1]["lts"])
ok("a computer follows every release unless told otherwise", rel.track(r) == "every")
src = rel.ubuntu_sources(r)
ok("the release comes from the computer's own Ubuntu sources (every pocket, both archives)", src["release"] == "resolute" and src["kind"] == "deb822" and len(src["uris"]) == 2, src)
ok("every release: the next one, six months on", rel.next_release(r)[1]["name"] == "stonking" and rel.next_release(r)[0]["version"] == "26.04")
rel.set_conf(r, "auto", "no"); rel.set_conf(r, "ubuntu", "lts")
ok("the track is set without losing the other settings", rel.track(r) == "lts" and osu.read_pairs(r / rel.CONF) == {"auto": "no", "ubuntu": "lts"}, (r / rel.CONF).read_text())
ok("long-term only: straight to the next long-term release", rel.next_release(r)[1]["name"] == "yonder")
rel.set_conf(r, "ubuntu", "stay")
ok("staying: no next release", rel.next_release(r)[1] is None)
rel.set_conf(r, "ubuntu", "every"); rel.set_conf(r, "auto", "yes")
(r / rel.RELEASES).write_text("noble 24.04 lts\n")
ok("a release Sunna OS's list doesn't know isn't moved from", rel.next_release(r) == ({"name": "resolute", "version": "", "lts": False}, None))
(r / rel.RELEASES).write_text(RELEASES)
(r / "etc/apt/sources.list.d/ubuntu.sources").write_text(UBUNTU.replace("resolute-security", "stonking-security"))
ok("sources that name two releases are refused, with both named", "resolute, stonking" in problem(rel.ubuntu_sources, r))
(r / "etc/apt/sources.list.d/ubuntu.sources").unlink()
(r / "etc/apt/sources.list").write_text("# old style\ndeb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://gb.archive.ubuntu.com/ubuntu/ resolute main universe\n"
                                       "deb http://security.ubuntu.com/ubuntu resolute-security main\ndeb-src http://gb.archive.ubuntu.com/ubuntu/ resolute main\n")
ok("old one-line sources are read too, options and all", rel.ubuntu_sources(r)["release"] == "resolute" and rel.ubuntu_sources(r)["kind"] == "list")
moved = rel.retarget((r / "etc/apt/sources.list").read_text(), "list", "resolute", "stonking")
ok("…and moved to the next release, every line (pockets and options kept)", "signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://gb.archive.ubuntu.com/ubuntu/ stonking main universe" in moved
   and "stonking-security main" in moved and "deb-src http://gb.archive.ubuntu.com/ubuntu/ stonking main" in moved and "resolute" not in moved.replace("# old style", ""), moved)
(r / "etc/apt/sources.list").unlink()
(r / "etc/apt/sources.list.d/ubuntu.sources").write_text(UBUNTU)
bare = make_root(home / "bare"); (bare / "etc/apt/sources.list.d/ubuntu.sources").unlink()
ok("no Ubuntu sources at all: said so", "don't name an Ubuntu release" in problem(rel.ubuntu_sources, bare))
ok("a mirror of Ubuntu's archive counts as Ubuntu's, a PPA doesn't", rel.is_ubuntu("https://mirrors.kernel.org/ubuntu/") and rel.is_ubuntu("http://gb.archive.ubuntu.com/ubuntu")
   and not rel.is_ubuntu("https://ppa.launchpadcontent.net/x/y/ubuntu") and not rel.is_ubuntu("https://repo.steampowered.com/steam/"))
moved = rel.retarget(UBUNTU + "\nTypes: deb\nURIs: https://example.com/other\nSuites: resolute\nComponents: main\n", "deb822", "resolute", "stonking")
ok("deb822 sources move every Ubuntu pocket and leave another archive's entry alone", "Suites: stonking stonking-updates stonking-backports" in moved and "Suites: stonking-security" in moved
   and "URIs: https://example.com/other\nSuites: resolute" in moved, moved)
eol = rel.retarget(UBUNTU, "deb822", "resolute", "stonking", {"https://archive.ubuntu.com/ubuntu": rel.OLD_RELEASES, "https://security.ubuntu.com/ubuntu": rel.OLD_RELEASES})
ok("…and can point at old-releases for a release past its support", eol.count("URIs: https://old-releases.ubuntu.com/ubuntu") == 2, eol)
ok("other software sources are found (a PPA, Steam's)", rel.other_sources(r) == ["etc/apt/sources.list.d/ppa.sources", "etc/apt/sources.list.d/steam.list"], rel.other_sources(r))
off = rel.turn_off((r / "etc/apt/sources.list.d/ppa.sources").read_text(), "deb822", "off for the move")
ok("…turned off the way apt knows (deb822: Enabled: no; one-line: commented)", "Enabled: no" in off and rel.stanzas(off)[0]["enabled"] == "no"
   and rel.turn_off("deb http://x/ y main\n# c\n", "list", "off").startswith("# off: deb http://x/ y main"))

# ------------------------------------------------------------------------------- apt's words
p = rel.parse_simulation(SIM)
ok("apt's simulation is read: upgrades, new packages, removals and what it kept back", p["upgrade"]["python3"] == ("3.14.3-0ubuntu2", "3.14.7-3") and p["new"] == {"libnew2": "2.0-1"}
   and p["remove"] == ["libold1"] and p["held"] == ["dbus", "dbus-bin"] and p["counts"] == [2, 1, 1, 2], p)
ok("sizes in apt's words, in bytes", rel.parse_size("Need to get 2,144 MB of archives.", "get") == 2144000000 and rel.parse_size("After this operation, 959 kB of additional disk space will be used.", "after") == 959000
   and rel.parse_size("After this operation, 1.5 GB disk space will be freed.", "after") == -1500000000 and rel.parse_size("nothing", "get") == -1)
ok("apt-cache policy's candidates, none as empty", rel.candidates("a:\n  Installed: 1\n  Candidate: 2\nb:amd64:\n  Installed: (none)\n  Candidate: (none)\n") == {"a": "2", "b": ""})
libs = rel.needed_libs(Path("/bin/ls"))
ok("a program's libraries are read from the program itself", "libc.so.6" in libs and rel.needed_libs(home / "nothing") == [] and rel.needed_libs(KIT / "README.md") == [], libs)
ok("…and which package each comes from (dpkg's records)", rel.lib_packages(r, ["libc.so.6", "libinput.so.10"], Fake()) == {"libc.so.6": "libc6", "libinput.so.10": "pkgfor-libinput"})
side = rel.apt_side()
ok("apt works beside the system: its own sources, lists and cache folder", "Dir::Etc::SourceList=/dev/null" in side and f"Dir::State::Lists=/{rel.STAGE}/lists" in side and f"Dir::Cache=/{rel.STAGE}/cache" in side)

# ------------------------------------------------------------------------------- getting a move ready
kit = make_kit(home / "kit")
r = make_root(home / "root2")
before = {f: f.read_bytes() for f in (r / "etc/apt").rglob("*") if f.is_file()}
fake = Fake()
st = rel.stage(r, runner=fake, kit=kit, room=10 << 30, log=lambda t: None, sha="b" * 40)
ok("a move is made ready: to the next release, with what it changes, its size and where Sunna's own files come from",
   st and st["to"] == "stonking" and st["version"] == "26.10" and st["from"] == "resolute" and st["download"] == 2144000000 and st["grows"] == 959000000 and st["qt"] == "6.11.2"
   and st["remove"] == ["libold1"] and st["sha"] == "b" * 40 and Path(st["tree"]) == kit.resolve(), st)
ok("…apt naming what it kept back (dbus, which newly needs dbus-broker) and the packages Sunna OS lists that aren't in yet",
   st["packages"] == ["dbus", "dbus-bin", "newly-listed"] and st["upgrade"] == 3 and st["new"] == 2, st)
ok("…every apt step beside the system, never on its own lists", all(f"Dir::State::Lists=/{rel.STAGE}/lists" in c for c in fake.calls if c[0] in ("apt-get", "apt-cache"))
   and any("--download-only" in c for c in fake.calls), [c[:3] for c in fake.calls])
ok("…the running system's sources and lists untouched", before == {f: f.read_bytes() for f in (r / "etc/apt").rglob("*") if f.is_file()} and (r / "var/lib/apt/lists/archive.ubuntu.com_ubuntu_dists_resolute_InRelease").is_file())
side_src = (r / rel.STAGE / "sources.list.d/ubuntu.sources").read_text()
ok("…with the new release's sources on the side, other sources left out", "Suites: stonking stonking-updates stonking-backports" in side_src and len(list((r / rel.STAGE / "sources.list.d").iterdir())) == 1)
ok("…and the other sources noted, to turn off at the move", st["others"] == ["etc/apt/sources.list.d/ppa.sources", "etc/apt/sources.list.d/steam.list"])
ok("the state says it (anyone may read it)", rel.load(r)["staged"]["to"] == "stonking" and (r / rel.STATE).stat().st_mode & 0o004)
v = rel.view(r)
ok("Software Update's view: the track, this release, the next, the ready move", v["known"] and v["track"] == "every" and v["now"]["version"] == "26.04" and v["next"]["version"] == "26.10"
   and v["staged"]["download"] == 2144000000 and v["set"] is False, v)

def try_stage(**over):
    rr = make_root(home / f"root-{len(list(home.iterdir()))}")
    kk = over.pop("kit", kit)
    return problem(rel.stage, rr, runner=Fake(**over), kit=kk, room=10 << 30, log=lambda t: None)
ok("nothing Sunna OS needs is taken away (a removal of one stops it)", "would take away python3-pyside6.qtcore" in try_stage(sim=SIM.replace("Remv libold1 [1.0-1]", "Remv python3-pyside6.qtcore [6.10.2-6ubuntu1]")))
ok("…nor anything the computer needs to start (the kernel)", "would take away linux-generic" in try_stage(sim=SIM.replace("Remv libold1 [1.0-1]", "Remv linux-generic [7.0.0-44.44]")))
ok("a package Sunna OS lists that the new release doesn't have stops it", "has no huginn-thing" in try_stage(policy={"huginn-thing": ""}))
ok("the compositor's libraries must still be there", "compositor needs libc.so.6" in try_stage(policy={"libc6": ""}))
ok("Sunna's Qt look must be built for the new release's Qt", "isn't built for Ubuntu 26.10's Qt 6.12.0" in try_stage(policy={"libqt6core6t64": "6.12.0+dfsg-1"}))
ok("a tree that hasn't been checked on the release doesn't move there", "isn't ready for Ubuntu 26.10 yet" in try_stage(kit=make_kit(home / "kit-old", "resolute 26.04 lts\n")))
ok("not enough room: said, with how much", "needs 5.3 GB free and there's 1.0 GB" in problem(rel.stage, make_root(home / "root-room"), runner=Fake(), kit=kit, room=1000000000, log=lambda t: None))
ok("lists that can't be fetched: said, nothing changed", "couldn't be fetched (E: Temporary failure resolving 'archive.ubuntu.com')" in try_stage(update=(100, "Err:1 https://archive.ubuntu.com/ubuntu stonking InRelease\nE: Temporary failure resolving 'archive.ubuntu.com'")))
r = make_root(home / "root-eol")
class Eol(Fake):
    def __call__(self, argv, timeout=0, env=None):
        if argv[0] == "apt-get" and "update" in argv:
            self.calls.append(list(argv))
            text = (r / rel.STAGE / "sources.list.d/ubuntu.sources").read_text()
            return (0, "Hit") if "old-releases" in text else (100, "E: The repository 'https://archive.ubuntu.com/ubuntu stonking Release' does not have a Release file.")
        return super().__call__(argv, timeout, env)
st = rel.stage(r, runner=Eol(), kit=kit, room=10 << 30, log=lambda t: None)
ok("a release past its support is fetched from old-releases instead", st and "URIs: https://old-releases.ubuntu.com/ubuntu" in (r / rel.STAGE / "sources.list.d/ubuntu.sources").read_text())
def pack(tree: Path, sha: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(tree, arcname=f"HuginnOS-{sha}")
    return buf.getvalue()
def get(url, timeout=60, cap=0):
    if url.endswith("/commits/huginn-os"):
        return json.dumps({"sha": "c" * 40, "commit": {"committer": {"date": "2026-11-29T10:00:00Z"}, "message": "Ubuntu moves\n\nmore"}}).encode()
    if url.endswith("/tar.gz/" + "c" * 40):
        return pack(kit, "c" * 40)
    raise rel.Problem("unexpected " + url)
r = make_root(home / "root-fetch")
st = rel.stage(r, runner=Fake(), get=get, room=10 << 30, log=lambda t: None)
ok("without a tree given, the newest Sunna OS on the branch is fetched and checked with the move", st and st["sha"] == "c" * 40 and st["date"] == "2026-11-29" and st["title"] == "Ubuntu moves"
   and Path(st["tree"]) == (r / rel.STAGE / "tree").resolve() and (r / rel.STAGE / "tree/apps/huginn_app.py").is_file(), st)
r = make_root(home / "root-stay"); rel.set_conf(r, "ubuntu", "stay")
ok("staying: nothing made ready", rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None) == {})
live = make_root(home / "live"); (live / "cdrom/casper").mkdir(parents=True)
ok("from the installation drive: nothing made ready, and why", "installation drive" in problem(rel.stage, live, runner=Fake(), kit=kit))

# ------------------------------------------------------------------------------- choosing it for the next start
r = make_root(home / "root3")
st = rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None, sha="b" * 40)
rel.set_for_restart(r)
ok("Move When I Restart points systemd's /system-update at the move", rel.is_set(r) and os.readlink(r / "system-update") == f"/{rel.STAGE}" and rel.view(r)["set"])
rel.set_for_restart(r, False)
ok("…and not moving after all takes it away", not (r / "system-update").is_symlink() and not rel.view(r)["set"])
(r / "var/lib/PackageKit").mkdir(parents=True); (r / rel.PK_PREPARED).write_text("x"); (r / "system-update").symlink_to("/var/lib/PackageKit/prepared-update")
rel.set_for_restart(r)
ok("a waiting PackageKit offline update gives way (the move brings everything up to date)", rel.is_set(r) and not (r / rel.PK_PREPARED).exists())
(r / "system-update").unlink(); (r / "system-update").symlink_to("/var/lib/fwupd")
ok("another kind of offline update isn't clobbered", "Another update is waiting" in problem(rel.set_for_restart, r) and os.readlink(r / "system-update") == "/var/lib/fwupd")
(r / "system-update").unlink()
ok("nothing ready: nothing to choose", "No move" in problem(rel.set_for_restart, make_root(home / "root-none")))

# ------------------------------------------------------------------------------- the move
calls = []
real_apply = osu.apply
def fake_apply(root, runner=None, log=None):
    calls.append(("apply", osu.load_state(root)["staged"]["kit"], (Path(root) / "etc/apt/sources.list.d/ubuntu.sources").read_text()))
    return {"failed": []}
osu.apply = fake_apply
class Streamer:
    def __init__(self, codes): self.codes, self.calls = list(codes), []
    def __call__(self, argv, on_line, env=None):
        self.calls.append(argv)
        for line in ("pmstatus:python3:12.5:Preparing python3", "pmstatus:systemd:57.1:Installing systemd", "Setting up systemd (261.3-0ubuntu3) ..."):
            on_line(line)
        return self.codes.pop(0)
r = make_root(home / "root4")
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None, sha="b" * 40); rel.set_for_restart(r)
for f in ("a_dists_stonking_InRelease", "b_dists_stonking_main_binary-amd64_Packages"):
    (r / rel.STAGE / "lists" / f).write_text("stonking lists\n")
pts, fake, s = FakePoints(), Fake(), Streamer([0])
said = []
done = rel.move(r, runner=fake, streamer=s, points=pts, log=said.append, real=True)
ok("the move: a restore point first, named for the release", pts.calls == [("create", "Before Ubuntu 26.10")] and said[0].startswith("Moving to Ubuntu 26.10: making a restore point"))
ok("…then apt's full upgrade from what was fetched, with what was named, keeping the computer's own settings files",
   s.calls and s.calls[0][:2] == ["apt-get", "-y"] and s.calls[0][-4:] == ["full-upgrade", "dbus", "dbus-bin", "newly-listed"] and "Dpkg::Options::=--force-confold" in s.calls[0]
   and f"Dir::Cache::Archives=/{rel.STAGE}/cache/archives" in s.calls[0], s.calls)
ok("…the sources now the new release's, the lists the ones fetched with them", "Suites: stonking stonking-updates" in (r / "etc/apt/sources.list.d/ubuntu.sources").read_text()
   and sorted(f.name for f in (r / "var/lib/apt/lists").glob("*")) == ["a_dists_stonking_InRelease", "b_dists_stonking_main_binary-amd64_Packages", "lock"])
ok("…other sources turned off, saying why", "Enabled: no" in (r / "etc/apt/sources.list.d/ppa.sources").read_text() and (r / "etc/apt/sources.list.d/steam.list").read_text().startswith("# Sunna OS: off while moving to Ubuntu 26.10"))
ok("…Sunna OS's own files put in place again from the fetched tree, after the new sources", calls and calls[-1][1] == str(kit.resolve()) and "stonking" in calls[-1][2])
osr = r / "etc/os-release"
ok("…and Sunna OS's identity kept, for the new release, in a file of its own (Ubuntu's base-files can't take it)", not osr.is_symlink() and "ID=huginn-os" in osr.read_text()
   and "VERSION_CODENAME=stonking" in osr.read_text() and "UBUNTU_CODENAME=stonking" in osr.read_text(), osr.read_text())
ok("…the start-up picture told how far along", ["plymouth", "change-mode", "--system-upgrade"] in fake.calls and ["plymouth", "system-update", "--progress=57"] in fake.calls
   and any(c[:2] == ["plymouth", "display-message"] and "leave the computer on" in c[2] for c in fake.calls))
ok("…and the result kept for Software Update, the fetched files gone", done["moved"] and rel.load(r)["last"]["version"] == "26.10" and rel.load(r)["last"]["point"] == 7
   and rel.load(r)["staged"] is None and not (r / rel.STAGE).exists() and rel.load(r)["last"]["others"] == ["etc/apt/sources.list.d/ppa.sources", "etc/apt/sources.list.d/steam.list"], rel.load(r))
ok("…after which the computer is on the next release, with nothing further for this track until the list grows", rel.next_release(r)[0]["name"] == "stonking" and rel.next_release(r)[1]["name"] == "tomorrow")

r = make_root(home / "root5")
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
before = {str(f.relative_to(r)): f.read_bytes() for f in (r / "etc/apt").rglob("*") if f.is_file()}
before_lists = sorted(f.name for f in (r / "var/lib/apt/lists").glob("*"))
pts, s = FakePoints(), Streamer([0])
why = problem(rel.move, r, runner=Fake(download=(100, "E: Failed to fetch https://archive.ubuntu.com/ubuntu/pool/main/s/systemd.deb")), streamer=s, points=pts, log=lambda t: None)
ok("packages missing at the move, with no network: nothing changed at all (sources and lists put back), the restore point let go",
   "weren't all there" in why and before == {str(f.relative_to(r)): f.read_bytes() for f in (r / "etc/apt").rglob("*") if f.is_file()}
   and sorted(f.name for f in (r / "var/lib/apt/lists").glob("*")) == before_lists and s.calls == [] and pts.calls == [("create", "Before Ubuntu 26.10"), ("forget", 7)], why)

r = make_root(home / "root6")
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
pts, fake, s = FakePoints(), Fake(), Streamer([100, 100])
done = rel.move(r, runner=fake, streamer=s, points=pts, log=lambda t: None)
ok("a move that fails part-way gets one go at mending (dpkg --configure -a, apt -f install), then another try", len(s.calls) == 2 and any(c[:3] == ["dpkg", "--configure", "-a"] for c in fake.calls)
   and any(c[:2] == ["apt-get", "-y"] and "-f" in c for c in fake.calls))
ok("…and when that fails too, the restore point is made the system again", pts.calls == [("create", "Before Ubuntu 26.10"), ("undo", 7)] and done["moved"] is False and done["back"] is True
   and "Setting up systemd" in done["why"] and rel.load(r)["last"]["back"] is True and rel.load(r)["staged"] is None, (pts.calls, done))
r = make_root(home / "root7")
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
pts, s = FakePoints(), Streamer([100, 0])
done = rel.move(r, runner=Fake(), streamer=s, points=pts, log=lambda t: None)
ok("…while one mended on the second go is a move like any other", done["moved"] and pts.calls == [("create", "Before Ubuntu 26.10")])
r = make_root(home / "root8")
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
src_before = (r / "etc/apt/sources.list.d/ubuntu.sources").read_text()
ok("no restore points: not moved, nothing changed", "needs restore points" in problem(rel.move, r, runner=Fake(), streamer=Streamer([0]), points=FakePoints(available=False))
   and (r / "etc/apt/sources.list.d/ubuntu.sources").read_text() == src_before)
ok("a restore point that can't be made: not moved, nothing changed", "No restore point could be made (btrfs said no)" in problem(rel.move, r, runner=Fake(), streamer=Streamer([0]), points=FakePoints(fail=True), log=lambda t: None)
   and (r / "etc/apt/sources.list.d/ubuntu.sources").read_text() == src_before)
(r / "sys/class/power_supply/BAT0").mkdir(parents=True); (r / "sys/class/power_supply/BAT0/type").write_text("Battery\n"); (r / "sys/class/power_supply/BAT0/capacity").write_text("22\n")
(r / "sys/class/power_supply/AC").mkdir(parents=True); (r / "sys/class/power_supply/AC/type").write_text("Mains\n"); (r / "sys/class/power_supply/AC/online").write_text("0\n")
done = rel.move(r, runner=Fake(), streamer=Streamer([0]), points=FakePoints())
ok("a laptop on a low battery isn't moved, and is told what to do", done["moved"] is False and done.get("later") and "plug the computer in" in done["why"] and (r / "etc/apt/sources.list.d/ubuntu.sources").read_text() == src_before)
(r / "sys/class/power_supply/AC/online").write_text("1\n")
ok("…plugged in, it is", rel.on_power(r) == (True, ""))
osu.apply = real_apply

# ------------------------------------------------------------------------------- the command
helper = [sys.executable, str(KIT / "apps/huginn_osupdate.py")]
def cmd(root, *words):
    return subprocess.run(helper + list(words), capture_output=True, text=True, env={**os.environ, "HUGINN_OSUPDATE_ROOT": str(root)})
r = make_root(home / "root9")
ok("“ubuntu-look” says this release and the next, as JSON, to anyone", json.loads(cmd(r, "ubuntu-look").stdout)["next"]["version"] == "26.10")
cmd(r, "ubuntu-lts")
ok("“ubuntu-lts” / “ubuntu-every” set the track", rel.track(r) == "lts" and (cmd(r, "ubuntu-every"), rel.track(r))[1] == "every")
cmd(r, "auto-off")
ok("switching automatic updates off keeps the track (and back on)", osu.read_pairs(r / rel.CONF) == {"ubuntu": "every", "auto": "no"} and (cmd(r, "auto-on"), osu.auto_wanted(r))[1])
rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
cmd(r, "ubuntu-stay")
ok("“ubuntu-stay” also lets go of a move that was ready", rel.track(r) == "stay" and rel.load(r)["staged"] is None and not (r / rel.STAGE).exists())
(r / "system-update").symlink_to("/var/lib/PackageKit/prepared-update")
res = cmd(r, "move-at-start")
ok("at start-up, another update's /system-update is left to it", res.returncode == 0 and (r / "system-update").is_symlink())
(r / "system-update").unlink()
rel.set_conf(r, "ubuntu", "every"); rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None); rel.set_for_restart(r)
res = cmd(r, "move-at-start")
ok("at start-up the move's link goes first (a failure never starts the move again and again), and a refusal is kept to show",
   res.returncode == 0 and not (r / "system-update").is_symlink() and "needs restore points" in rel.load(r)["problem"], (res.stdout[-200:], res.stderr[-200:]))
ok("an unknown word explains itself", cmd(r, "ubuntu-frob").returncode == 64)

r = make_root(home / "root10"); rel.set_conf(r, "ubuntu", "stay")
ok("the timer leaves a computer that stays alone", rel.auto(r) == "")
rel.set_conf(r, "ubuntu", "every"); rel.set_conf(r, "auto", "no")
ok("…and one with automatic updates off", rel.auto(r) == "")
rel.set_conf(r, "auto", "yes"); rel.stage(r, runner=Fake(), kit=kit, room=10 << 30, log=lambda t: None)
ok("…and doesn't fetch again a move that's ready", rel.auto(r) == "")
ok("the mover's refusals are the updater's own kind (the timer catches them)", rel.Problem is osu.Problem)

# ------------------------------------------------------------------------------- Qt parts for more than one Qt
parts, why = osu.qt_parts_for(kit, "6.11.2")
ok("a tree carries Sunna's Qt parts for another release's Qt in a folder of its own, picked by version", parts and not why and (kit / "prebuilt/qt-6.11/huginn-qt.for").is_file()
   and osu.read_pairs(kit / "prebuilt/qt-6.11/huginn-qt.for")["qt"] == "6.11.2")
ok("…the image's own Qt still from prebuilt/", osu.qt_parts_for(kit, "6.10.5")[0] and not osu.qt_parts_for(kit, "6.12.0")[0] and "6.10.2 and 6.11.2" in osu.qt_parts_for(kit, "6.12.0")[1])
(kit / "qt/theme.cpp").write_text("// changed\n")
ok("…and only for exactly the tree's Qt sources", "sources changed" in osu.qt_parts_for(kit, "6.11.2")[1])

shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
