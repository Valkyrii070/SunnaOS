"""LHDC for Bluetooth headphones, built on this computer. Huginn OS ships none of it (third_party/lhdc/README.md).
The encoder is downloaded from Google's Android source and is only used if it's the tree Google published. It's built
with Rust, then PipeWire's Bluetooth plugin is built with it from /usr/share/huginn/lhdc/pipewire-bluez5. Ubuntu's
plugin files are set aside (dpkg-divert) while this one is in, and come back when it's taken out.

    huginn-lhdc status              what's here, as JSON (anyone: Settings › Bluetooth reads it)
    huginn-lhdc add                 download, check, build and put it in (root: huginn-first-start runs this)
    huginn-lhdc remove              take it out and put Ubuntu's files back (root)
    huginn-lhdc start add|remove    either one as a background job that carries on when Settings is closed (root:
                                    Settings, through huginn-system-settings and pkexec); its progress is in status

Exit 0 when done. Exit 75 when it should be tried again later: the network let it down, or another run is going.
huginn-first-start doesn't count that as one of a task's three tries. Exit 1 for anything else, said on stderr.
"""
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

MULTIARCH = sysconfig.get_config_var("MULTIARCH") or "x86_64-linux-gnu"
SHARE = Path("/usr/share/huginn/lhdc")                  # pipewire-bluez5/ and encoder/ (Huginn's shims), from the kit
STATE = Path("/var/lib/huginn/lhdc.json")               # readable by everyone, for Settings
WORK = Path("/var/cache/huginn/lhdc")                   # the build; removed when it's done
LOG = Path("/var/log/huginn-lhdc.log")
LOCK = Path("/run/huginn-lhdc.lock")
PLUGINS = Path(f"/usr/lib/{MULTIARCH}/spa-0.2/bluez5")  # where PipeWire looks: Ubuntu's libspa-0.2-bluetooth
LIBDIR = Path(f"/usr/local/lib/{MULTIARCH}")             # the encoder (ld.so.conf has it)
LIB = "liblhdcv5.so"
CODEC = "libspa-codec-bluez5-lhdc.so"
SET_ASIDE = ".ubuntu"                                    # Ubuntu's files while this one is in (dpkg-divert --local)
UNIT = "huginn-lhdc"
HELPER = "/usr/libexec/huginn-lhdc"
TRY_LATER = 75                                           # EX_TEMPFAIL
MAX_TARBALL = 32 << 20

# Where the encoder comes from: Google first, the GitHub copy only when Google can't be reached. "checks" are git's
# ids of what has to match (a whole tree, a folder or one file); only what's checked is used.
GOOGLE = {"name": "Google's Android source",
          "url": "https://android.googlesource.com/platform/packages/modules/Bluetooth/+archive/"
                 "c77db469de80f86660bc053bec4dee0c5d4b947c/system/audio/codecs/lhdcv5.tar.gz",
          "root": "", "checks": {"": "ae18507b0f80d4bc4eea55edb7e1b2a27ebd211a"}}
MIRROR = {"name": "a copy of Google's source on GitHub",
          "url": "https://codeload.github.com/DBeidachazi/liblhdcv5/tar.gz/0df76b08196dc26e460404189279b17a7101af74",
          "root": "liblhdcv5-0df76b08196dc26e460404189279b17a7101af74/aosp",
          "checks": {"src": "bcd9a20f98c6c6456bbe2446e1fda19ae70feb1b",                      # the same tree as Google's
                     "include/lhdcv5BT.h": "d0bb767566bdf56b0a5f5a380c836a1993bb9a1f",       # the same file as Google's
                     "include/lhdcv5_api.h": "66299797a94d35df2d76b6ac5c0d6f9a273cc066",     # Google's, (void) in one line
                     "Cargo.toml": "000522cef696b856951ecef6fcd86cb3a9ff7000"}}              # crate type, opt-level
SOURCES = (GOOGLE, MIRROR)
NEEDED = ("Cargo.toml", "src/lib.rs", "src/lhdcv5BT_enc.c", "include/lhdcv5BT.h", "include/lhdcv5_api.h")

# Ubuntu's packages to build with. What wasn't installed before goes again afterwards (save libraries the plugin
# turns out to need at run time).
TOOLS = ["cargo", "rustc", "gcc", "libc6-dev", "pkg-config", "meson", "ninja-build", "libdbus-1-dev", "libbluetooth-dev",
         "libsbc-dev", "libldacbt-enc-dev", "libldacbt-abr-dev", "libfreeaptx-dev", "libopus-dev", "liblc3-dev",
         "libusb-1.0-0-dev", "libglib2.0-dev", "libglib2.0-dev-bin", "modemmanager-dev"]
APT = ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-y", "-o", "DPkg::Lock::Timeout=900"]
# the network or a server letting it down, in apt's, cargo's and curl's words
PASSING = ("Failed to fetch", "Temporary failure resolving", "Could not resolve", "Couldn't resolve", "Could not connect",
           "Connection failed", "Connection timed out", "Connection refused", "Unable to connect", "Hash Sum mismatch",
           "Some index files failed to download", "failed to download", "spurious network error", "SSL connect error",
           "failed to query replaced source registry", "download of config.json failed", "timed out")


class Failed(Exception):
    """It didn't work; the words are fit to show."""


class TryLater(Exception):
    """The network (or another run) is in the way: not this computer's fault, so it's tried again later."""


def run(argv: list, env: dict = None, cwd: Path = None) -> tuple:
    """(exit code, what it said): everything it said goes to the log too."""
    try:
        r = subprocess.run([str(a) for a in argv], env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace")
        code, text = r.returncode, (r.stdout or "") + (r.stderr or "")
    except OSError as err:
        code, text = 127, str(err)
    try:
        with LOG.open("a", encoding="utf-8") as log:
            log.write(f"$ {' '.join(str(a) for a in argv)}\n{text}{'' if text.endswith(chr(10)) or not text else chr(10)}[{code}]\n")
    except OSError:
        pass
    return code, text


RUN = run                                                # tests put a stand-in here


def last_line(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").strip().splitlines() if ln.strip()]
    errors = [ln for ln in lines if re.match(r"^(E:|error|ERROR|meson\.build:\d+)", ln)]
    return ((errors or lines or ["no reason given"])[-1])[:220]


def must(argv: list, what: str, env: dict = None, cwd: Path = None) -> str:
    code, text = RUN(argv, env, cwd)
    if code != 0:
        if any(p in text for p in PASSING):
            raise TryLater(f"{what}: the network let it down ({last_line(text)})")
        raise Failed(f"{what} didn't work: {last_line(text)}")
    return text


# ---------------------------------------------------------------------------------------------- state
def read_state() -> dict:
    try:
        st = json.loads(STATE.read_text())
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(**changes) -> dict:
    import huginn_store
    st = read_state()
    st.update(changes)
    huginn_store.write_json(STATE, st, mode=0o644, indent=1, trailing_newline=True)
    return st


def plugin_version() -> str:
    """Which plugin source this is: a new one in a Huginn update means LHDC wants building again."""
    try:
        return hashlib.sha1((SHARE / "pipewire-bluez5" / "COMMITS.txt").read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


def ubuntu_version() -> str:
    code, text = RUN(["dpkg-query", "-W", "-f", "${Version}", "libspa-0.2-bluetooth"])
    return text.strip() if code == 0 else ""


def alive(pid) -> bool:
    try:
        return bool(pid) and "huginn" in Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace")
    except (OSError, ValueError):
        return False


def job_running() -> bool:
    code, text = RUN(["systemctl", "is-active", f"{UNIT}.service"])
    return text.strip() in ("active", "activating", "reloading")


def status() -> dict:
    st = read_state()
    have = (PLUGINS / CODEC).exists() and (LIBDIR / LIB).exists()
    state = st.get("state", "none")
    busy = state in ("building", "removing") and (alive(st.get("pid")) or job_running())
    if busy:
        shown = state
    elif have:
        shown = "ready"
    elif state in ("building", "removing"):
        shown, st["error"] = "failed", st.get("error") or "It stopped before it finished."
    elif state in ("failed", "waiting"):
        shown = state
    else:
        shown = "none"
    return {"state": shown, "step": st.get("step", "") if busy else "", "error": st.get("error", "") if shown in ("failed", "waiting") else "",
            "when": st.get("when", 0) if have else 0, "source": st.get("source", "") if have else "",
            "outdated": bool(have and st.get("plugin") and st.get("plugin") != plugin_version())}


# ---------------------------------------------------------------------------------------------- the encoder's source
def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_ids(files: dict) -> dict:
    """Git's id of every file and folder in {"path/in/tree": (mode, bytes)}, the whole tree as "": what Google's
    Gitiles and GitHub show for the same files."""
    ids = {p: blob_id(data) for p, (_mode, data) in files.items()}

    def tree(prefix: str) -> str:
        entries = {}
        for path, (mode, _data) in files.items():
            if prefix and not path.startswith(prefix + "/"):
                continue
            name, sub, _rest = (path[len(prefix) + 1:] if prefix else path).partition("/")
            entries[name] = ("40000", "") if sub else (mode, ids[path])
        body = b""
        for name in sorted(entries, key=lambda n: (n + "/" if entries[n][0] == "40000" else n).encode()):
            mode, oid = entries[name]
            if mode == "40000":
                oid = tree(f"{prefix}/{name}" if prefix else name)
            body += f"{mode} {name}".encode() + b"\0" + bytes.fromhex(oid)
        ids[prefix] = hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()
        return ids[prefix]

    tree("")
    return ids


def read_tarball(data: bytes, root: str) -> dict:
    """{"path": (git mode, bytes)} of the files under root, read without writing anything; any path that would
    step outside makes the whole tarball no good."""
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            for m in tar:
                name = m.name
                while name.startswith("./"):
                    name = name[2:]
                name = name.rstrip("/")
                if root:
                    if not name.startswith(root + "/"):
                        continue
                    name = name[len(root) + 1:]
                if not name or m.isdir() or m.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                    continue
                if name.startswith("/") or any(part in ("", ".", "..") for part in name.split("/")):
                    raise Failed(f"the download has a file outside its folder ({m.name[:80]})")
                if m.issym():
                    files[name] = ("120000", m.linkname.encode())
                elif m.isfile():
                    files[name] = ("100755" if m.mode & 0o111 else "100644", tar.extractfile(m).read())
    except (tarfile.TarError, EOFError, OSError) as err:
        raise Failed(f"the download isn't a readable tarball ({err})")
    if "Cargo.toml" not in files:                         # (in case the folder came inside one of its own name)
        tops = {p.split("/", 1)[0] for p in files}
        if len(tops) == 1 and f"{next(iter(tops))}/Cargo.toml" in files:
            top = next(iter(tops)) + "/"
            files = {p[len(top):]: v for p, v in files.items()}
    return files


def matches(files: dict, checks: dict) -> bool:
    ids = tree_ids(files)
    return all(ids.get(path) == want for path, want in checks.items())


def only_checked(files: dict, checks: dict) -> dict:
    if "" in checks:
        return dict(files)
    return {p: v for p, v in files.items() if any(p == c or p.startswith(c + "/") for c in checks)}


def download(url: str) -> bytes:
    host = url.split("/")[2]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "huginn-lhdc (Sunna OS)"})
        with urllib.request.urlopen(req, timeout=90) as r:
            data = r.read(MAX_TARBALL + 1)
    except urllib.error.HTTPError as err:
        if err.code >= 500 or err.code == 429:
            raise TryLater(f"{host} isn't answering right now ({err.code})")
        raise Failed(f"{host} doesn't have it ({err.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise TryLater(f"Could not connect to {host} ({getattr(err, 'reason', err)})")
    if len(data) > MAX_TARBALL:
        raise Failed(f"what came from {host} is far bigger than the encoder")
    return data


FETCH = download                                         # tests put a stand-in here


def fetch_encoder() -> tuple:
    """(where it came from, {path: (mode, bytes)}) of the encoder, checked; TryLater when nothing could be reached."""
    said, wrong = [], False
    for src in SOURCES:
        try:
            files = read_tarball(FETCH(src["url"]), src["root"])
        except TryLater as err:
            said.append(str(err))
            continue
        except Failed as err:
            said.append(f"{src['name']}: {err}")
            wrong = True
            continue
        if not matches(files, src["checks"]):
            said.append(f"what came from {src['name']} isn't what Google published")
            wrong = True
            continue
        files = only_checked(files, src["checks"])
        missing = [p for p in NEEDED if p not in files]
        if missing:
            said.append(f"{src['name']} doesn't have {', '.join(missing)}")
            wrong = True
            continue
        return src, files
    if wrong:
        raise Failed("The encoder wasn't used: " + "; ".join(said))
    raise TryLater("; ".join(said))


def write_tree(files: dict, into: Path) -> None:
    if into.exists():
        shutil.rmtree(into)
    for path, (mode, data) in files.items():
        dest = into / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000":
            continue                                     # (none in the encoder; nothing that links is used)
        dest.write_bytes(data)
    api = into / "include" / "lhdcv5_api.h"              # C wants (void) for "takes nothing"; the only change
    api.write_text(api.read_text().replace("void lhdcv5_enc_ffi_init();", "void lhdcv5_enc_ffi_init(void);"))


# ---------------------------------------------------------------------------------------------- packages
def installed_packages() -> set:
    code, text = RUN(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${binary:Package}\n"])
    return {ln.split("\t", 1)[1].strip() for ln in text.splitlines() if ln.startswith("ii") and "\t" in ln}


def owners(sofiles: list) -> set:
    """The packages that hold the libraries these files load."""
    paths = set()
    for f in sofiles:
        _code, text = RUN(["ldd", str(f)])
        paths |= {m.group(1) for m in re.finditer(r"=>\s+(/\S+)", text)}
    pkgs = set()
    for p in sorted(paths):
        variants = [p, "/usr" + p] if p.startswith("/lib") else [p, p.replace("/usr/lib/", "/lib/", 1)]
        for cand in variants:
            code, text = RUN(["dpkg-query", "-S", cand])
            if code == 0:
                pkgs |= {x.strip() for x in text.split(": ", 1)[0].split(",") if x.strip()}
                break
    return pkgs


def tidy_tools(st: dict, keep: set = frozenset()) -> None:
    """Take out the build tools this added (save `keep`, which the plugin needs, kept as if asked for)."""
    tools = [p for p in st.get("tools", []) if p not in keep]
    if keep:
        must(["apt-mark", "manual", *sorted(keep)], "Keeping what LHDC needs")
    if tools:
        # (only if that's all that would go: something installed meanwhile that needs one of them stays, with it)
        _code, plan = RUN(APT + ["-s", "purge", *tools])
        going = set(re.findall(r"^(?:Purg|Remv) (\S+)", plan, re.M))
        extra = sorted({g.split(":")[0] for g in going} - {t.split(":")[0] for t in tools})
        if extra:
            write_state(tools=[], note=f"The build tools were left in: taking them out would take {', '.join(extra[:4])} too")
            return
        code, text = RUN(APT + ["purge", *tools])
        if code != 0:
            raise Failed(f"The build tools couldn't be taken out again: {last_line(text)}")
    write_state(tools=[], kept=sorted(set(read_state().get("kept", [])) | keep))


# ---------------------------------------------------------------------------------------------- putting it in, taking it out
def diverted() -> set:
    """Ubuntu's plugin files set aside by this (local diversions to *.ubuntu in the plugin folder)."""
    _code, text = RUN(["dpkg-divert", "--list", f"{PLUGINS}/*"])
    out = set()
    for m in re.finditer(r"^local diversion of (\S+) to (\S+)$", text, re.M):
        if m.group(2) == m.group(1) + SET_ASIDE:
            out.add(Path(m.group(1)).name)
    return out


def owned(path: Path) -> bool:
    """A package's file (so dpkg would put its own back over ours unless it's set aside)."""
    return path.exists() and RUN(["dpkg-query", "-S", str(path)])[0] == 0


def place(src: Path, dest: Path) -> None:
    tmp = dest.with_name(f".{dest.name}.huginn-new")
    shutil.copyfile(src, tmp)
    tmp.chmod(0o644)
    os.replace(tmp, dest)


def put_in(lib: Path, built: list) -> list:
    names, aside = [], diverted()
    try:
        LIBDIR.mkdir(parents=True, exist_ok=True)
        place(lib, LIBDIR / LIB)
        must(["ldconfig"], "Updating the library cache")
        for f in built:
            dest = PLUGINS / f.name
            if f.name not in aside and owned(dest):       # (Ubuntu's: set aside; ours from before: just replaced)
                must(["dpkg-divert", "--local", "--rename", "--divert", f"{dest}{SET_ASIDE}", "--add", dest], "Setting Ubuntu's plugin aside")
                aside.add(f.name)
            place(f, dest)
            names.append(f.name)
    except (Failed, TryLater, OSError):
        take_out(names)
        raise
    return names


def take_out(names) -> None:
    """Ours out, Ubuntu's back: every diverted file, the codec (no package has it), and what the state says."""
    aside = diverted()
    for name in sorted(set(names) | aside | {CODEC}):
        path = PLUGINS / name
        if name in aside:
            path.unlink(missing_ok=True)
            must(["dpkg-divert", "--local", "--rename", "--divert", f"{path}{SET_ASIDE}", "--remove", path], "Putting Ubuntu's plugin back")
        elif name == CODEC or name in names:
            path.unlink(missing_ok=True)
    (LIBDIR / LIB).unlink(missing_ok=True)
    RUN(["ldconfig"])


# ---------------------------------------------------------------------------------------------- the work
def step(words: str) -> None:
    write_state(step=words, pid=os.getpid())


def add() -> None:
    write_state(state="building", step="", error="", pid=os.getpid())
    before = installed_packages()
    step("Getting the tools to build it")
    must(APT + ["update"], "Looking for Ubuntu's packages")
    try:
        must(APT + ["install", "--no-install-recommends", *TOOLS], "Adding the build tools")
    finally:
        added = sorted(installed_packages() - before)
        write_state(tools=sorted(set(read_state().get("tools", [])) | set(added)))

    step("Downloading the encoder from Google's Android source")
    src, files = fetch_encoder()
    if WORK.exists():
        shutil.rmtree(WORK)
    tree = WORK / "encoder"
    write_tree(files, tree)

    step("Building the encoder")
    env = dict(os.environ, CARGO_HOME=str(WORK / "cargo"), CARGO_TARGET_DIR=str(WORK / "target"), CARGO_TERM_COLOR="never",
               CARGO_NET_RETRY="5", CARGO_PROFILE_RELEASE_OPT_LEVEL="3", CARGO_PROFILE_RELEASE_OVERFLOW_CHECKS="false",
               RUSTFLAGS="-C relocation-model=pic" + (" -C target-feature=-fma" if MULTIARCH.startswith(("x86_64", "i386", "i686")) else ""))
    shutil.copyfile(SHARE / "encoder" / "Cargo.lock", tree / "Cargo.lock")
    must(["nice", "-n", "19", "cargo", "rustc", "--release", "--locked", "--lib", "--crate-type", "staticlib",
          "--manifest-path", tree / "Cargo.toml"], "Building the encoder", env)
    out = WORK / "out"
    (out / "lib").mkdir(parents=True)
    (out / "include" / "lhdcv5").mkdir(parents=True)
    (out / "pkgconfig").mkdir()
    for h in ("lhdcv5BT.h", "lhdcv5_api.h"):
        shutil.copyfile(tree / "include" / h, out / "include" / "lhdcv5" / h)
    lib = out / "lib" / LIB
    must(["cc", "-O2", "-fPIC", "-shared", "-ffunction-sections", "-fdata-sections", "-I", tree / "include", "-I", SHARE / "encoder",
          tree / "src" / "lhdcv5BT_enc.c", WORK / "target" / "release" / "liblhdcv5.a", f"-Wl,-soname,{LIB}", "-Wl,--gc-sections",
          f"-Wl,--version-script={SHARE / 'encoder' / 'lhdcv5.map'}", "-Wl,-z,defs", "-lm", "-lpthread", "-ldl", "-o", lib], "Linking the encoder")
    must(["strip", "--strip-unneeded", lib], "Trimming the encoder")      # (Rust's symbols: 13 MB of the library otherwise)
    (out / "pkgconfig" / "lhdcv5.pc").write_text(
        f"prefix={out}\nlibdir=${{prefix}}/lib\nincludedir=${{prefix}}/include\n\nName: lhdcv5\nDescription: LHDC V5 encoder, built here\n"
        "Version: 0.1.0\nLibs: -L${libdir} -llhdcv5 -lm\nCflags: -I${includedir}/lhdcv5\n")

    step("Building PipeWire's Bluetooth plugin with it")
    env = dict(os.environ, PKG_CONFIG_PATH=str(out / "pkgconfig"))
    must(["meson", "setup", WORK / "plugin", SHARE / "pipewire-bluez5", "--prefix=/usr", f"--libdir=lib/{MULTIARCH}",
          "--buildtype=release", "-Dlhdc=enabled"], "Setting up the plugin's build", env)
    must(["nice", "-n", "19", "ninja", "-C", WORK / "plugin"], "Building the plugin", env)
    built = sorted((WORK / "plugin" / "spa" / "plugins" / "bluez5").glob("*.so"))
    if not {"libspa-bluez5.so", CODEC} <= {f.name for f in built}:
        raise Failed("The plugin's build finished without the LHDC codec in it")

    step("Putting it in")
    needs = owners([lib, *built]) & set(read_state().get("tools", []))
    names = put_in(lib, built)
    write_state(files=names, source=src["name"], when=int(time.time()), plugin=plugin_version(), ubuntu=ubuntu_version())

    step("Tidying up")
    tidy_tools(read_state(), needs)
    shutil.rmtree(WORK, ignore_errors=True)
    write_state(state="ready", step="", error="", pid=0)


def remove() -> None:
    write_state(state="removing", step="Putting Ubuntu's Bluetooth plugin back", error="", pid=os.getpid())
    take_out(read_state().get("files", []))
    st = read_state()
    if st.get("tools"):
        step("Taking out the build tools")
        tidy_tools(st)
    if st.get("kept"):                                   # (as they were: kept only for LHDC, apt can tidy them now)
        RUN(["apt-mark", "auto", *st["kept"]])
    shutil.rmtree(WORK, ignore_errors=True)
    write_state(state="none", step="", error="", pid=0, files=[], kept=[], source="", when=0, plugin="", ubuntu="")


def start(action: str) -> int:
    """For Settings: the same work as a transient service, so closing Settings doesn't stop it."""
    if job_running():
        return 0
    write_state(state="building" if action == "add" else "removing", step="Starting", error="", pid=0)
    code, text = RUN(["systemd-run", f"--unit={UNIT}", "--collect", "--no-block", "--quiet", "--property=Nice=10", "--",
                      "/usr/bin/systemd-inhibit", "--what=sleep", "--mode=block", "--who=Sunna OS",
                      f"--why={'Building' if action == 'add' else 'Taking out'} LHDC for Bluetooth headphones", HELPER, action])
    if code != 0:
        write_state(state="failed", step="", error=f"It couldn't start: {last_line(text)}")
        print(f"huginn-lhdc: it couldn't start: {last_line(text)}", file=sys.stderr)
        return 1
    return 0


def main(argv: list) -> int:
    if argv[1:] == ["status"]:
        print(json.dumps(status()))
        return 0
    if len(argv) < 2 or argv[1] not in ("add", "remove", "start") or argv[1] == "start" and argv[2:] not in (["add"], ["remove"]):
        print("usage: huginn-lhdc status | add | remove | start add|remove", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("huginn-lhdc: this changes the system, so it runs as root", file=sys.stderr)
        return 1
    if argv[1] == "start":
        return start(argv[2])
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("huginn-lhdc: it's already being done; try again later", file=sys.stderr)
            return TRY_LATER
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            LOG.write_text(f"huginn-lhdc {argv[1]}, {time.strftime('%Y-%m-%d %H:%M:%S')}\n")   # (the latest run's only)
            (add if argv[1] == "add" else remove)()
        except TryLater as err:
            write_state(state="waiting", step="", error=str(err), pid=0)
            print(f"huginn-lhdc: {err}", file=sys.stderr)
            return TRY_LATER
        except (Failed, OSError) as err:
            st = write_state(state="failed", step="", error=str(err), pid=0)
            if argv[1] == "add" and st.get("tools"):
                try:
                    tidy_tools(st)
                except (Failed, TryLater):
                    pass
            shutil.rmtree(WORK, ignore_errors=True)
            print(f"huginn-lhdc: {err}", file=sys.stderr)
            return 1
    print("huginn-lhdc: LHDC is in; it's used from the next sign-in" if argv[1] == "add" else "huginn-lhdc: Ubuntu's Bluetooth plugin is back")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
