"""LHDC built on the person's computer (apps/huginn_lhdc.py, third_party/lhdc). Covered here:
- the kit ships no encoder;
- git's tree ids, against git itself;
- reading Gitiles' and GitHub's tarballs, refusing ones that step outside;
- which source is used and when: Google first, the GitHub copy only when Google can't be reached or doesn't match,
  and only the parts with known hashes;
- the whole build against a fake system: Ubuntu's files set aside and put back, build tools taken out again save
  what the plugin needs, a failed build leaving nothing behind, the network giving "try later";
- the background job Settings starts, and status;
- the installer's switch, the plan and first start's step, Settings' row.
Usage: lhdc_test.py <kit root>   (never as root)"""
import io, json, os, subprocess, sys, tarfile, tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="lhdc-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(KIT / "apps")]
import huginn_lhdc as lh
import huginn_first_start as fs
import huginn_install_engine as eng
import huginn_osupdate as osu

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

# ================================================================================ the kit ships no encoder
names = {p.name for p in KIT.rglob("*") if p.is_file() and ".git" not in p.parts}
check("no encoder in the kit: none of Google's LHDC sources are in it",
      not names & {"lhdcv5BT_enc.c", "lhdc_api.rs", "lhdc_enc_header.rs", "kiss_fft.rs", "lhdcv5_api.h", "lhdcv5BT.h"}, sorted(names & {"lhdcv5BT_enc.c", "lhdc_api.rs"}))
lhdc_dir = KIT / "third_party/lhdc"
check("what the kit has for it: PipeWire's plugin source and Sunna's shims",
      (lhdc_dir / "pipewire-bluez5/meson.build").is_file() and (lhdc_dir / "encoder/Cargo.lock").is_file() and (lhdc_dir / "encoder/log/log.h").is_file()
      and (lhdc_dir / "encoder/lhdcv5.map").is_file() and (lhdc_dir / "pipewire-bluez5/spa/plugins/bluez5/a2dp-codec-lhdc.c").is_file())
check("the plugin only builds LHDC when the encoder is there (auto), and says so", "option('lhdc', type : 'feature', value : 'auto'"
      in (lhdc_dir / "pipewire-bluez5/meson_options.txt").read_text())
check("Ubuntu's Bluetooth fixes are noted as applied", "bluez5-require-RegisterApplication-support.patch" in (lhdc_dir / "pipewire-bluez5/COMMITS.txt").read_text())
wanted = osu.wanted_files(KIT)
check("updates carry the build files to /usr/share/huginn/lhdc", "usr/share/huginn/lhdc/pipewire-bluez5/meson.build" in wanted
      and "usr/share/huginn/lhdc/encoder/Cargo.lock" in wanted)
bs = (KIT / "scripts/build.sh").read_text()
check("the image puts them there too, after the browser's folder (the same one) is emptied and filled",
      bs.find('rm -rf "$CHROOT/usr/share/huginn"\n') < bs.find('cp -r --no-preserve=ownership "$ROOT"/third_party/lhdc/.') and bs.find('rm -rf "$CHROOT/usr/share/huginn"\n') > 0)
check("the command is in the image, and Settings' helper starts it", (KIT / "config/overlay/usr/libexec/huginn-lhdc").stat().st_mode & 0o111
      and 'exec /usr/libexec/huginn-lhdc start "$2"' in (KIT / "config/overlay/usr/libexec/huginn-system-settings").read_text())
r = subprocess.run(["sh", str(KIT / "config/overlay/usr/libexec/huginn-system-settings"), "lhdc", "steal"], capture_output=True, text=True)
check("the helper takes only add or remove", r.returncode == 2 and "lhdc add or lhdc remove" in r.stderr, r.stderr)

# ================================================================================ git's ids
files = {"Cargo.toml": ("100644", b'[package]\nname = "lhdcv5"\n'), "src/lib.rs": ("100644", b"pub mod enc;\n"),
         "src/lhdcv5BT_enc.c": ("100644", b"int x;\n"), "src/enc/mod.rs": ("100644", b"// enc\n"), "src-x.txt": ("100644", b"a sorting trap\n"),
         "include/lhdcv5BT.h": ("100644", b"#pragma once\n"), "include/lhdcv5_api.h": ("100644", b"void lhdcv5_enc_ffi_init();\nint y;\n"),
         "generate.bash": ("100755", b"#!/bin/bash\n"), "Android.bp": ("100644", b"rust_ffi {}\n")}
ids = lh.tree_ids(files)
repo = Path(tempfile.mkdtemp(prefix="git-", dir=home))
for path, (mode, data) in files.items():
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_bytes(data)
    (repo / path).chmod(0o755 if mode == "100755" else 0o644)
env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
tree = subprocess.run(["git", "-C", str(repo), "write-tree"], capture_output=True, text=True, env=env).stdout.strip()
sub = {ln.split()[3]: ln.split()[2] for ln in subprocess.run(["git", "-C", str(repo), "ls-tree", tree], capture_output=True, text=True, env=env).stdout.splitlines()}
check("the whole tree's id is git's (a folder sorts as name/, after src-x.txt)", ids[""] == tree, (ids[""], tree))
check("a folder's id and a file's id are git's", ids["src"] == sub["src"] and ids["Cargo.toml"] == sub["Cargo.toml"] and ids["generate.bash"] == sub["generate.bash"])

# ================================================================================ tarballs
def tarball(entries, gz=True):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz" if gz else "w") as t:
        for name, mode, data in entries:
            info = tarfile.TarInfo(name)
            if mode == "dir":
                info.type = tarfile.DIRTYPE
                t.addfile(info)
            elif mode == "sym":
                info.type, info.linkname = tarfile.SYMTYPE, data
                t.addfile(info)
            else:
                info.size, info.mode = len(data), 0o755 if mode == "100755" else 0o644
                t.addfile(info, io.BytesIO(data))
    return buf.getvalue()

google_tar = tarball([(p, m, d) for p, (m, d) in files.items()])
got = lh.read_tarball(google_tar, "")
check("Gitiles' tarball (the folder's files at the top) reads back as the same tree", lh.tree_ids(got)[""] == tree)
top = "liblhdcv5-0df76b0/aosp"
mirror_files = dict(files, **{"Cargo.toml": ("100644", b'[package]\nname = "lhdcv5"\n[lib]\ncrate-type = ["staticlib"]\n'),
                              "include/lhdcv5_api.h": ("100644", b"void lhdcv5_enc_ffi_init(void);\nint y;\n"), "Cargo.lock": ("100644", b"# theirs\n")})
mirror_tar = tarball([("liblhdcv5-0df76b0/", "dir", b""), ("liblhdcv5-0df76b0/Makefile", "100644", b"all:\n")]
                     + [(f"{top}/{p}", m, d) for p, (m, d) in mirror_files.items()])
got = lh.read_tarball(mirror_tar, top)
check("GitHub's tarball: only what's under its aosp folder", set(got) == set(mirror_files))
got = lh.read_tarball(tarball([(f"lhdcv5/{p}", m, d) for p, (m, d) in files.items()]), "")
check("a folder that comes inside one of its own name is unwrapped", lh.tree_ids(got)[""] == tree)
for name, bad_tar in (("../outside", tarball([("../evil.rs", "100644", b"x")])), ("/absolute", tarball([("/etc/evil", "100644", b"x")])),
                      ("a/../../b", tarball([("src/../../evil", "100644", b"x")]))):
    try:
        lh.read_tarball(bad_tar, "")
        check(f"a tarball with {name} is refused", False)
    except lh.Failed:
        check(f"a tarball with {name} is refused", True)
try:
    lh.read_tarball(b"<html>not a tarball</html>", "")
    check("a web page isn't a tarball", False)
except lh.Failed:
    check("a web page isn't a tarball", True)
got = lh.read_tarball(tarball([("link", "sym", "Cargo.toml"), ("Cargo.toml", "100644", b"x")]), "")
check("a link is kept as git keeps one (its target)", got["link"] == ("120000", b"Cargo.toml"))

# ================================================================================ which source
mids = lh.tree_ids(mirror_files)
lh.SOURCES = (dict(lh.GOOGLE, checks={"": tree}),
              dict(lh.MIRROR, root=top, checks={"src": ids["src"], "include/lhdcv5BT.h": ids["include/lhdcv5BT.h"],
                                                "include/lhdcv5_api.h": mids["include/lhdcv5_api.h"], "Cargo.toml": mids["Cargo.toml"]}))
check("the real checks: Google's whole folder, and from the copy, Google's own src tree and BT header",
      lh.GOOGLE["checks"] == {"": "ae18507b0f80d4bc4eea55edb7e1b2a27ebd211a"} and lh.MIRROR["checks"]["src"] == "bcd9a20f98c6c6456bbe2446e1fda19ae70feb1b"
      and lh.MIRROR["checks"]["include/lhdcv5BT.h"] == "d0bb767566bdf56b0a5f5a380c836a1993bb9a1f" and "android.googlesource.com" in lh.GOOGLE["url"])
asked = []
def fetcher(answers):
    def fetch(url):
        asked.append(url)
        a = answers[url]
        if isinstance(a, Exception):
            raise a
        return a
    return fetch
G, M = lh.GOOGLE["url"], lh.MIRROR["url"]
lh.FETCH = fetcher({G: google_tar, M: mirror_tar})
src, got = lh.fetch_encoder()
check("Google answers and matches: Google's is used, all of it, and the copy isn't asked", src["url"] == G and set(got) == set(files) and asked == [G])
asked.clear()
lh.FETCH = fetcher({G: lh.TryLater("Could not connect to android.googlesource.com"), M: mirror_tar})
src, got = lh.fetch_encoder()
check("Google can't be reached: the copy, and only its checked parts (no Cargo.lock, Android.bp or stray files of theirs)",
      src["url"] == M and set(got) == {"src/lib.rs", "src/lhdcv5BT_enc.c", "src/enc/mod.rs", "include/lhdcv5BT.h", "include/lhdcv5_api.h", "Cargo.toml"}, sorted(got))
tampered = tarball([(p, m, d + (b"// changed\n" if p == "src/lib.rs" else b"")) for p, (m, d) in files.items()])
lh.FETCH = fetcher({G: tampered, M: mirror_tar})
src, got = lh.fetch_encoder()
check("Google's doesn't match (changed on the way): not used; the copy, which matches Google's hashes, is", src["url"] == M)
mirror_bad = tarball([(f"{top}/{p}", m, d + (b"x" if p == "src/enc/mod.rs" else b"")) for p, (m, d) in mirror_files.items()])
lh.FETCH = fetcher({G: lh.TryLater("Could not connect"), M: mirror_bad})
try:
    lh.fetch_encoder()
    check("a copy whose src differs from Google's is never used", False)
except lh.Failed as err:
    check("a copy whose src differs from Google's is never used (a failure, not 'try later')", "isn't what Google published" in str(err), str(err))
lh.FETCH = fetcher({G: lh.TryLater("Could not connect to android.googlesource.com"), M: lh.TryLater("Could not connect to codeload.github.com")})
try:
    lh.fetch_encoder()
    check("neither reached: try later", False)
except lh.TryLater as err:
    check("neither reached: try later, naming both", "googlesource" in str(err) and "codeload" in str(err))
lh.FETCH = fetcher({G: lh.Failed("android.googlesource.com doesn't have it (404)"), M: lh.TryLater("Could not connect")})
try:
    lh.fetch_encoder()
    check("Google says it isn't there and the copy can't be reached: a failure", False)
except lh.Failed:
    check("Google says it isn't there and the copy can't be reached: a failure", True)
out = Path(home) / "tree"
lh.write_tree(files, out)
check("written out, with C's (void) the only change", (out / "include/lhdcv5_api.h").read_bytes() == b"void lhdcv5_enc_ffi_init(void);\nint y;\n"
      and (out / "src/lib.rs").read_bytes() == files["src/lib.rs"][1])

# ================================================================================ the build, against a fake system
root = Path(home) / "sys"
lh.SHARE, lh.STATE, lh.WORK, lh.LOG = root / "share/lhdc", root / "var/lib/huginn/lhdc.json", root / "var/cache/huginn/lhdc", root / "var/log/huginn-lhdc.log"
lh.LOCK, lh.PLUGINS, lh.LIBDIR = root / "run/huginn-lhdc.lock", root / "usr/lib/x86_64-linux-gnu/spa-0.2/bluez5", root / "usr/local/lib/x86_64-linux-gnu"
for f in ("encoder/Cargo.lock", "encoder/lhdcv5.map", "encoder/log/log.h", "pipewire-bluez5/COMMITS.txt", "pipewire-bluez5/meson.build"):
    (lh.SHARE / f).parent.mkdir(parents=True, exist_ok=True)
    (lh.SHARE / f).write_text(f"{f}\n")
lh.PLUGINS.mkdir(parents=True)
lh.LOG.parent.mkdir(parents=True)
UBUNTU = ["libspa-bluez5.so", "libspa-codec-bluez5-sbc.so", "libspa-codec-bluez5-ldac.so"]
for n in UBUNTU:
    (lh.PLUGINS / n).write_bytes(b"ubuntu " + n.encode())
lh.FETCH = fetcher({G: google_tar, M: mirror_tar})


class Fake:
    def __init__(self):
        self.packages = {"libc6:amd64", "libsbc1:amd64", "libspa-0.2-bluetooth:amd64", "python3"}
        self.owned = {str(lh.PLUGINS / n) for n in UBUNTU}
        self.diverts, self.calls, self.fail, self.active, self.extra_purge = {}, [], {}, False, []
        self.tools_bring = {"rustc", "cargo", "meson", "libsbc-dev:amd64", "libnewrt1:amd64"}

    def __call__(self, argv, env=None, cwd=None):
        a = [str(x) for x in argv]
        self.calls.append(a)
        for key, (code, text) in self.fail.items():
            if key in " ".join(a):
                return code, text
        if a[:3] == ["dpkg-query", "-W", "-f"]:
            if a[3] == "${Version}":
                return 0, "1.6.2-1ubuntu1.3"
            return 0, "".join(f"ii \t{p}\n" for p in sorted(self.packages))
        if a[:2] == ["dpkg-query", "-S"]:
            p = a[2]
            if p in self.owned:
                return 0, f"libspa-0.2-bluetooth:amd64: {p}\n"
            if p.endswith("libsbc.so.1"):
                return 0, f"libsbc1:amd64: {p}\n"
            if p == "/usr/lib/x86_64-linux-gnu/libnewrt.so.1":
                return 0, f"libnewrt1:amd64: {p}\n"
            return 1, f"dpkg-query: no path found matching pattern {p}\n"
        if a[:2] == ["env", "DEBIAN_FRONTEND=noninteractive"]:
            rest = a[a.index("apt-get") + 4:]
            if rest == ["update"]:
                return 0, "Reading package lists...\n"
            if rest[:2] == ["install", "--no-install-recommends"]:
                assert set(rest[2:]) == set(lh.TOOLS), rest
                self.packages |= self.tools_bring
                return 0, "Setting up rustc ...\n"
            if rest[:2] == ["-s", "purge"]:
                return 0, "".join(f"Purg {p} [1]\n" for p in rest[2:] + self.extra_purge)
            if rest[0] == "purge":
                self.packages -= set(rest[1:])
                self.purged = rest[1:]
                return 0, ""
        if a[:2] == ["apt-mark", "manual"] or a[:2] == ["apt-mark", "auto"]:
            self.marked = (a[1], a[2:])
            return 0, ""
        if a[:4] == ["nice", "-n", "19", "cargo"]:
            assert "--locked" in a and a[a.index("--crate-type") + 1] == "staticlib" and env["CARGO_PROFILE_RELEASE_OPT_LEVEL"] == "3", a
            assert "target-feature=-fma" in env["RUSTFLAGS"] and Path(env["CARGO_HOME"]).is_relative_to(lh.WORK)
            t = Path(env["CARGO_TARGET_DIR"]) / "release/liblhdcv5.a"
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_bytes(b"rust")
            return 0, "Finished release\n"
        if a[0] == "cc":
            assert "-Wl,-z,defs" in a and any(x.startswith("-Wl,--version-script=") for x in a)
            Path(a[a.index("-o") + 1]).write_bytes(b"built liblhdcv5")
            return 0, ""
        if a[:2] == ["meson", "setup"]:
            assert "-Dlhdc=enabled" in a and "lhdcv5.pc" in os.listdir(env["PKG_CONFIG_PATH"])
            Path(a[2]).mkdir(parents=True)
            return 0, ""
        if a[:4] == ["nice", "-n", "19", "ninja"]:
            d = Path(a[-1]) / "spa/plugins/bluez5"
            d.mkdir(parents=True)
            for n in ("libspa-bluez5.so", "libspa-codec-bluez5-sbc.so", "libspa-codec-bluez5-ldac.so", lh.CODEC):
                (d / n).write_bytes(b"ours " + n.encode())
            return 0, "[67/67] Linking\n"
        if a[0] == "ldd":
            return 0, ("\tlibsbc.so.1 => /lib/x86_64-linux-gnu/libsbc.so.1 (0x1)\n\tlibnewrt.so.1 => /usr/lib/x86_64-linux-gnu/libnewrt.so.1 (0x2)\n"
                       if "bluez5" in a[1] else "\tlibc.so.6 => /usr/lib/x86_64-linux-gnu/libc.so.6 (0x3)\n")
        if a[:2] == ["strip", "--strip-unneeded"]:
            assert Path(a[2]).name == lh.LIB
            return 0, ""
        if a == ["ldconfig"]:
            return 0, ""
        if a[:2] == ["dpkg-divert", "--list"]:
            return 0, "".join(f"local diversion of {p} to {t}\n" for p, t in sorted(self.diverts.items()))
        if a[0] == "dpkg-divert" and "--add" in a:
            p, t = a[-1], a[a.index("--divert") + 1]
            assert p not in self.diverts, f"diverted twice: {p}"
            os.rename(p, t)
            self.diverts[p] = t
            return 0, ""
        if a[0] == "dpkg-divert" and "--remove" in a:
            p = a[-1]
            if os.path.exists(p):
                return 2, f"dpkg-divert: error: rename involves overwriting '{p}' with different file, not allowed\n"
            os.rename(self.diverts.pop(p), p)
            return 0, ""
        if a[:2] == ["systemctl", "is-active"]:
            return (0, "active\n") if self.active else (3, "inactive\n")
        if a[0] == "systemd-run":
            return 0, ""
        raise AssertionError(f"unexpected command: {a}")


fake = lh.RUN = Fake()
lh.add()
st = json.loads(lh.STATE.read_text())
check("built and in: the state says so, from Google, with the plugin version", st["state"] == "ready" and st["source"] == "Google's Android source"
      and st["plugin"] == lh.plugin_version() and st["ubuntu"] == "1.6.2-1ubuntu1.3", st)
check("ours are where PipeWire looks", all((lh.PLUGINS / n).read_bytes().startswith(b"ours") for n in UBUNTU + [lh.CODEC]))
check("Ubuntu's are set aside (dpkg-divert, *.ubuntu), each once, and the codec no package has isn't",
      set(fake.diverts) == {str(lh.PLUGINS / n) for n in UBUNTU} and all((lh.PLUGINS / (n + ".ubuntu")).read_bytes().startswith(b"ubuntu") for n in UBUNTU))
check("the encoder is in /usr/local, and the library cache knows", (lh.LIBDIR / lh.LIB).read_bytes() == b"built liblhdcv5" and ["ldconfig"] in fake.calls)
check("the build tools went again, all but the library the plugin loads (kept, as if asked for)",
      set(fake.purged) == {"rustc", "cargo", "meson", "libsbc-dev:amd64"} and fake.marked == ("manual", ["libnewrt1:amd64"])
      and "libnewrt1:amd64" in fake.packages and "libsbc1:amd64" in fake.packages, (fake.purged, fake.marked))
check("nothing of the build is left", not lh.WORK.exists() and st["tools"] == [])
check("status: ready, not outdated", lh.status()["state"] == "ready" and not lh.status()["outdated"])
(lh.SHARE / "pipewire-bluez5/COMMITS.txt").write_text("a newer plugin\n")
check("status: an update brought a newer plugin source, so it wants building again", lh.status()["outdated"])

fake.calls.clear()
lh.add()
check("built again: Ubuntu's stay set aside (no second diversion), ours replaced", json.loads(lh.STATE.read_text())["state"] == "ready"
      and not [c for c in fake.calls if c[0] == "dpkg-divert" and "--add" in c] and not lh.status()["outdated"])

lh.remove()
st = json.loads(lh.STATE.read_text())
check("taken out: Ubuntu's files are back as they were, the codec and encoder are gone",
      all((lh.PLUGINS / n).read_bytes().startswith(b"ubuntu") for n in UBUNTU) and not (lh.PLUGINS / lh.CODEC).exists()
      and not (lh.LIBDIR / lh.LIB).exists() and not fake.diverts and not list(lh.PLUGINS.glob("*.ubuntu")))
check("taken out: what was kept for it is apt's to tidy again, and the state is clean", fake.marked == ("auto", ["libnewrt1:amd64"])
      and st["state"] == "none" and st["files"] == [] and lh.status()["state"] == "none")

# a failed build: nothing put in, tools out again, says why
fake.tools_bring = {"rustc", "cargo"}
fake.fail = {"19 ninja": (1, "FAILED: a2dp-codec-lhdc.c.o\nerror: 'LHDC_QUALITY_X' undeclared\n")}
real_euid = os.geteuid
os.geteuid = lambda: 0                                   # (main() checks; nothing here runs as root)
lh.write_state(tools=[])
code = lh.main(["huginn-lhdc", "add"])
st = json.loads(lh.STATE.read_text())
check("a failed build: exit 1, failed, the compiler's line shown", code == 1 and st["state"] == "failed" and "undeclared" in st["error"], st.get("error"))
check("a failed build: Ubuntu's untouched, tools out again, nothing left", not fake.diverts and all((lh.PLUGINS / n).read_bytes().startswith(b"ubuntu") for n in UBUNTU)
      and set(fake.purged) == {"rustc", "cargo"} and not lh.WORK.exists() and lh.status()["state"] == "failed")
# the network
fake.fail = {"19 cargo": (101, "error: failed to download from `https://index.crates.io/config.json`\nCaused by: Could not resolve host: index.crates.io\n")}
code = lh.main(["huginn-lhdc", "add"])
st = json.loads(lh.STATE.read_text())
check("crates.io out of reach: try later (75), waiting, tools kept for next time", code == lh.TRY_LATER and st["state"] == "waiting"
      and set(st["tools"]) >= {"rustc", "cargo"} and lh.status()["state"] == "waiting", st)
fake.fail = {}
lh.FETCH = fetcher({G: lh.TryLater("Could not connect to android.googlesource.com (timed out)"), M: lh.TryLater("Could not connect to codeload.github.com")})
code = lh.main(["huginn-lhdc", "add"])
check("Google and the copy out of reach: try later", code == lh.TRY_LATER and json.loads(lh.STATE.read_text())["state"] == "waiting")
lh.FETCH = fetcher({G: google_tar, M: mirror_tar})
fake.extra_purge = ["huginn-desktop"]
code = lh.main(["huginn-lhdc", "add"])
st = json.loads(lh.STATE.read_text())
check("tools that something else came to need are left in, not taken with it", code == 0 and st["state"] == "ready" and "huginn-desktop" in st.get("note", "")
      and "rustc" in fake.packages, st.get("note"))
fake.extra_purge = []
# two at once
import fcntl
lh.LOCK.parent.mkdir(parents=True, exist_ok=True)
with lh.LOCK.open("w") as held:
    fcntl.flock(held, fcntl.LOCK_EX)
    check("while one is running, another is told to try later", lh.main(["huginn-lhdc", "remove"]) == lh.TRY_LATER)
check("remove works with Ubuntu's set aside from before", lh.main(["huginn-lhdc", "remove"]) == 0 and not fake.diverts)

# the job Settings starts
fake.calls.clear()
check("start: a transient unit that keeps the computer awake runs the same command", lh.main(["huginn-lhdc", "start", "add"]) == 0
      and any(c[0] == "systemd-run" and "--unit=huginn-lhdc" in c and "/usr/bin/systemd-inhibit" in c and c[-2:] == [lh.HELPER, "add"] for c in fake.calls))
fake.active = True
check("status while it runs: building, with its step", lh.status()["state"] == "building" and lh.status()["step"] == "Starting")
fake.calls.clear()
check("start while it's running: nothing more is started", lh.main(["huginn-lhdc", "start", "remove"]) == 0 and not [c for c in fake.calls if c[0] == "systemd-run"])
fake.active = False
check("status after it stopped half way: failed, said so", lh.status()["state"] == "failed" and lh.status()["error"])
check("start takes only add or remove", lh.main(["huginn-lhdc", "start", "steal"]) == 2 and lh.main(["huginn-lhdc", "frobnicate"]) == 2)
os.geteuid = real_euid
check("not as root: refused", lh.main(["huginn-lhdc", "add"]) == 1)

# ================================================================================ the installer, the plan, first start
plan = {"mode": "erase", "disk": "/dev/sdb", "user": {"name": "astrid", "password": "huginn-test-only"}, "extras": {"codecs": "download", "lhdc": True}}
check("the plan asks for LHDC: built at the first start", "lhdc" in eng.first_start_tasks(plan)["build"]
      and "lhdc" not in eng.first_start_tasks(dict(plan, extras={"codecs": "download"}))["build"])
steps = fs.plan_steps(eng.first_start_tasks(plan))
lstep = [s for s in steps if s[0] == "build-lhdc"]
check("first start: a step that runs huginn-lhdc add, after Ubuntu's lists are fetched", lstep and lstep[0][2] == [["/usr/libexec/huginn-lhdc", "add"]]
      and steps[0][0] == "update" and lstep[0][0].startswith(fs.APT_STEPS))
fs.STATE = Path(home) / "fs"
fs.STATE.mkdir()
fs.TASKS, fs.STATUS, fs.LISTS = fs.STATE / "first-start.json", fs.STATE / "first-start.status.json", fs.STATE / "lists"
fs.LISTS.mkdir()
(fs.LISTS / "archive.ubuntu.com_ubuntu_dists_resolute_main_binary-amd64_Packages").write_text("Package: x\n")
fs.online = lambda: True
class R:
    def __init__(self, code, err=""):
        self.returncode, self.stdout, self.stderr = code, "", err
def runner(cmd, **kw):
    return R(75, "huginn-lhdc: Building the encoder: the network let it down (failed to reach crates.io)") if cmd[0] == "/usr/libexec/huginn-lhdc" else R(0)
tasks = {"packages": [], "build": ["lhdc"], "flathub": True, "flatpaks": []}
fs.TASKS.write_text(json.dumps(tasks))
code = fs.run_all(tasks, runner)
stt = json.loads(fs.STATUS.read_text())
check("first start: LHDC told to try later isn't one of its three tries; it waits", code == fs.OFFLINE and stt["failed"].get("build-lhdc", 0) == 0
      and "update" in stt["done"] + ["update"] and any("network let it down" in n for n in stt["notes"]), stt)
code = fs.run_all(tasks, lambda cmd, **kw: R(0))
check("first start: and then it's done", code == 0 and "build-lhdc" in json.loads(fs.STATUS.read_text())["done"])

from PySide6.QtCore import QCoreApplication
app = QCoreApplication.instance() or QCoreApplication([])
import huginn_installer as hi
inst = hi.Installer(demo=True)
check("installer: LHDC is off unless ticked", inst._extras["lhdc"] is False and "lhdc" in inst._plan()["extras"])
inst.setExtra("lhdc", True)
extras_row = [r for r in inst._summary() if r["label"] == "Extras"]
check("installer: ticked, it's in the plan and the summary", inst._plan()["extras"]["lhdc"] is True and extras_row and "LHDC built on this computer" in extras_row[0]["value"])
qml = (KIT / "apps/qml/Installer.qml").read_text()
check("installer page: the switch says Sunna doesn't include it and where it comes from", 'objectName: "lhdc"' in qml and "Google's Android source" in qml)

# ================================================================================ Settings › Bluetooth
import huginn_settings as hs
helper = Path(home) / "huginn-lhdc"
helper.write_text("#!/bin/sh\n")
helper.chmod(0o755)
hs.LHDC = str(helper)
answers = {}
hs.RUN = lambda argv, stdin=None, timeout=40: answers.get(argv[0] if argv[0] != "systemctl" else "systemctl", (1, "", ""))
answers[str(helper)] = (0, json.dumps({"state": "ready", "when": 2000, "source": "Google's Android source", "outdated": False}), "")
answers["systemctl"] = (0, "ExecMainStartTimestamp=@1000\n", "")
st = hs.load_lhdc()
check("Settings: ready, and sound started before it was built, so it asks to restart sound", st["state"] == "ready" and st["needsRestart"] is True)
answers["systemctl"] = (0, "ExecMainStartTimestamp=@3000\n", "")
check("Settings: sound started since: nothing to restart", hs.load_lhdc()["needsRestart"] is False)
answers[str(helper)] = (0, "not json", "")
check("Settings: an answer it can't read is 'unavailable', not a crash", hs.load_lhdc()["state"] == "unavailable")
hs.LHDC = str(Path(home) / "missing")
check("Settings: no helper, no LHDC row", hs.load_lhdc()["state"] == "unavailable")
s = hs.SystemSettings(demo=True)
check("Settings (preview): LHDC starts out not built", s._state["bluetooth"]["lhdc"]["state"] == "none")
s.addLhdc()
check("Settings (preview): built, then asks to restart sound", s._state["bluetooth"]["lhdc"]["state"] == "ready" and s._state["bluetooth"]["lhdc"]["needsRestart"])
s.restartSound()
s.removeLhdc()
check("Settings (preview): restarted, then taken out", s._state["bluetooth"]["lhdc"]["state"] == "none" and not s._state["bluetooth"]["lhdc"]["needsRestart"])
page = (KIT / "apps/qml/SetBluetooth.qml").read_text()
check("Settings page: follows the build while it runs, offers build, try again, restart and remove",
      "Backend.refreshLhdc()" in page and "Backend.addLhdc()" in page and "Backend.restartSound()" in page and "Backend.removeLhdc()" in page and "Try again" in page)

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
