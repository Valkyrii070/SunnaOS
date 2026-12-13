#!/usr/bin/env python3
"""Code, round thirteen: dev containers finished, and Git for every folder of a workspace. Dev Container Features
(fetched from a stand-in OCI registry on localhost with a token, as ghcr.io does, checked against their digests,
unpacked safely, put in order, installed by a Dockerfile Code writes), Docker Compose projects (Code's override file,
what the Compose files do said first), both started by huginn_container.py in the terminal against a stand-in engine;
then a workspace of three folders, two of them repositories, in the backend and in the real window.
Usage: code_round13_test.py <kit root>   (not as root)"""
import hashlib, io, json, os, shutil, subprocess, sys, tarfile, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="code13-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
                  GIT_AUTHOR_NAME="Astrid Berg", GIT_AUTHOR_EMAIL="astrid@example.com", GIT_COMMITTER_NAME="Astrid Berg", GIT_COMMITTER_EMAIL="astrid@example.com")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


def tgz(files: dict, prefix="./") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode() if isinstance(text, str) else text
            info = tarfile.TarInfo(prefix + name if not name.startswith(("/", "..")) else name)
            info.size, info.mode = len(data), 0o755 if name.endswith(".sh") else 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def feature(fid, options=None, **more):
    meta = dict({"id": fid, "version": "1.0.0", "name": fid.title(), "options": options or {}}, **more)
    return {"devcontainer-feature.json": json.dumps(meta), "install.sh": f"#!/bin/sh\necho installing {fid}\n"}


# ---------------------------------------------------------------- a stand-in registry: tokens, manifests, blobs
BLOBS, TAGS, SEEN = {}, {}, []


def publish(repo, tag, data, lie=False):
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    BLOBS[digest] = data + (b"tampered" if lie else b"")
    TAGS[(repo, tag)] = digest
    return digest


class Registry(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):                                          # noqa: N802
        SEEN.append((self.path, self.headers.get("Authorization", "")))
        port = self.server.server_address[1]
        if self.path.startswith("/token"):
            return self.send(200, json.dumps({"token": "good-token"}).encode())
        if self.headers.get("Authorization") != "Bearer good-token":
            return self.send(401, b"{}", extra={"WWW-Authenticate": f'Bearer realm="http://127.0.0.1:{port}/token",service="stand-in",scope="repository:x:pull"'})
        parts = self.path.split("/")
        if "/manifests/" in self.path:
            repo, tag = "/".join(parts[2:parts.index("manifests")]), parts[-1]
            digest = TAGS.get((repo, tag))
            if not digest:
                return self.send(404)
            man = {"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                   "layers": [{"mediaType": "application/vnd.devcontainers.layer.v1+tar", "digest": digest, "size": len(BLOBS[digest])}]}
            return self.send(200, json.dumps(man).encode(), "application/vnd.oci.image.manifest.v1+json")
        if "/blobs/" in self.path:
            data = BLOBS.get(parts[-1])
            return self.send(200, data, "application/octet-stream") if data else self.send(404)
        return self.send(404)


reg = ThreadingHTTPServer(("127.0.0.1", 0), Registry)
threading.Thread(target=reg.serve_forever, daemon=True).start()
R = f"localhost:{reg.server_address[1]}"
publish("test/features/base-tools", "1", tgz(feature("base-tools", containerEnv={"TOOLS_HOME": "/opt/tools"})))
publish("test/features/hello", "1", tgz(feature("hello", {"greeting": {"type": "string", "default": "hello"}, "loud": {"type": "boolean", "default": False}},
                                                dependsOn={f"{R}/test/features/base-tools:1": {}}, postCreateCommand="hello --check")))
publish("test/features/powerful", "2", tgz(feature("powerful", privileged=True, capAdd=["SYS_PTRACE"], mounts=[{"type": "volume", "source": "dind", "target": "/var/lib/docker"}],
                                                   entrypoint="/usr/local/share/start.sh")))
publish("test/features/liar", "1", tgz(feature("liar")), lie=True)
publish("test/features/escape", "1", tgz({"devcontainer-feature.json": "{}", "install.sh": "x", "../../evil.sh": "boom"}, prefix=""))

# ---------------------------------------------------------------- a stand-in engine (docker, with compose)
bindir = Path(home) / "bin"
bindir.mkdir()
(bindir / "docker").write_text(r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
S = Path(os.environ["FAKE_ENGINE"]); a = sys.argv[1:]
with open(S / "log", "a") as f: f.write(json.dumps(a) + "\n")
def st(name): p = S / ("state-" + name); return p.read_text() if p.exists() else ""
def put(name, v): (S / ("state-" + name)).write_text(v)
if a[0] == "compose":
    rest, files, i = a[1:], [], 0
    while i < len(rest) and rest[i].startswith("-"):
        if rest[i] == "-f": files.append(rest[i + 1])
        i += 2
    sub = rest[i] if i < len(rest) else ""
    if sub == "version": print("Docker Compose version v2.0.0-stand-in"); sys.exit(0)
    name = ""
    for f in files:
        if f.endswith(".json"):
            for svc in json.load(open(f)).get("services", {}).values(): name = svc.get("container_name") or name
    if sub == "up": put(name, "running"); sys.exit(0)
    if sub == "stop": put(name, "stopped"); sys.exit(0)
    if sub == "down": (S / ("state-" + name)).unlink(missing_ok=True); sys.exit(0)
    sys.exit(0)
if a[0] == "inspect":
    s = st(a[-1]); sys.exit(print("true" if s == "running" else "false") or 0) if s else sys.exit(1)
if a[:2] == ["image", "inspect"]:
    if a[-1] in os.environ.get("FAKE_IMAGES", "").split(","): print("vscode"); sys.exit(0)
    sys.exit(1)
if a[0] == "pull":
    os.environ["FAKE_IMAGES"] = ""; sys.exit(0)
if a[0] == "build": print("built"); sys.exit(0)
if a[0] == "run": put(a[a.index("--name") + 1], "running"); sys.exit(0)
if a[0] == "start": put(a[-1], "running"); sys.exit(0)
if a[0] == "exec": sys.exit(0)
sys.exit(0)
""")
(bindir / "docker").chmod(0o755)
fake = Path(home) / "engine"
fake.mkdir()
os.environ["FAKE_ENGINE"] = str(fake)
os.environ["FAKE_IMAGES"] = "mcr.microsoft.com/devcontainers/base:ubuntu"
os.environ["PATH"] = str(bindir) + os.pathsep + os.environ["PATH"]


def log(since=0):
    p = fake / "log"
    return [json.loads(x) for x in p.read_text().splitlines()][since:] if p.exists() else []


import huginn_container as hc
import huginn_features as hf


def backend_checks():
    # ---- naming a Feature
    base = Path(home) / "proj" / ".devcontainer"
    base.mkdir(parents=True)
    ref = hf.parse_ref("ghcr.io/devcontainers/features/node:1")
    ok("a Feature's name: registry, repository, version", (ref["kind"], ref["registry"], ref["repo"], ref["tag"], ref["short"], ref["id"]) ==
       ("oci", "ghcr.io", "devcontainers/features/node", "1", "node", "ghcr.io/devcontainers/features/node"), ref)
    ok("…no version is the latest; a digest pins it", hf.parse_ref("ghcr.io/a/b")["tag"] == "latest" and hf.parse_ref("ghcr.io/a/b@sha256:" + "0" * 64)["digest"].startswith("sha256:"))
    ok("…a folder beside devcontainer.json, and a .tgz at an https address", hf.parse_ref("./tool", base)["kind"] == "local" and hf.parse_ref("https://example.com/devcontainer-feature-go.tgz")["short"] == "go")

    def refused(text, b=base):
        try:
            hf.parse_ref(text, b)
            return ""
        except hf.FeatureError as err:
            return str(err)
    ok("refused: a folder outside .devcontainer, a plain http address, a name that isn't one", "inside .devcontainer" in refused("../../etc") and "isn't a Feature's name" in refused("http://x/y.tgz")
       and "isn't a Feature's name" in refused("Not A Name!"))
    ok("an option's variable, as the spec makes it", hf.env_name("version") == "VERSION" and hf.env_name("install-tools") == "INSTALL_TOOLS" and hf.env_name("3d.mode") == "_D_MODE")
    meta = {"options": {"version": {"default": "lts"}, "installTools": {"type": "boolean", "default": True}}}
    ok("options: defaults, what devcontainer.json gives (a string alone is the version), true and false spelt out",
       hf.options_for(meta, "18") == {"VERSION": "18", "INSTALLTOOLS": "true"} and hf.options_for(meta, {"installTools": False, "extra": 1}) == {"VERSION": "lts", "INSTALLTOOLS": "false", "EXTRA": "1"}
       and hf.options_for(meta, True) == {"VERSION": "lts", "INSTALLTOOLS": "true"})

    # ---- fetching, from a registry that wants a token
    SEEN.clear()
    folder = hf.fetch(hf.parse_ref(f"{R}/test/features/hello:1"), say=lambda t: None)
    ok("fetched: the registry's token asked for when it said 401, then the manifest and the blob, unpacked", (folder / "install.sh").is_file()
       and json.loads((folder / "devcontainer-feature.json").read_text())["id"] == "hello" and SEEN[0][1] == "" and any(p.startswith("/token") for p, _ in SEEN)
       and any("/blobs/" in p and a == "Bearer good-token" for p, a in SEEN), SEEN)
    ok("…kept under the cache by its digest", str(folder).startswith(str(hf.cache_dir())) and folder.name == TAGS[("test/features/hello", "1")].replace(":", "-"))
    SEEN.clear()
    hf.fetch(hf.parse_ref(f"{R}/test/features/hello:1"), say=lambda t: None)
    ok("…and fetched again, only the manifest is asked for (the blob's already here)", not any("/blobs/" in p for p, _ in SEEN), SEEN)

    def fails(text):
        try:
            hf.fetch(hf.parse_ref(text, base), say=lambda t: None)
            return ""
        except hf.FeatureError as err:
            return str(err)
    ok("a blob that isn't what its digest says is refused, and nothing is unpacked", "digest differs" in fails(f"{R}/test/features/liar:1")
       and not (hf.cache_dir() / TAGS[("test/features/liar", "1")].replace(":", "-")).exists())
    ok("a Feature holding a file outside its own folder isn't unpacked", "outside its own folder" in fails(f"{R}/test/features/escape:1") and not (Path(home) / "evil.sh").exists())
    ok("one the registry hasn't: said so", "no such Feature" in fails(f"{R}/test/features/nothing:1"))

    # ---- planning: dependsOn, installsAfter, the order override, a Feature of the project's own
    tool = base / "local-tool"
    tool.mkdir()
    for k, v in feature("local-tool", installsAfter=[f"{R}/test/features/hello"]).items():
        (tool / k).write_text(v)
    feats = {"./local-tool": {}, f"{R}/test/features/hello:1": {"greeting": "hej"}}
    items = hf.plan(feats, base, say=lambda t: None)
    ok("in order: what hello depends on (fetched though not named), hello, then the one that goes after it", [it["short"] for it in items] == ["base-tools", "hello", "local-tool"]
       and items[0]["why"] == "needed by hello", [(it["short"], it["why"]) for it in items])
    first = hf.plan(feats, base, order_first=["./local-tool"], say=lambda t: None)
    ok("overrideFeatureInstallOrder goes first, over installsAfter (but never before what's depended on)", [it["short"] for it in first] == ["local-tool", "base-tools", "hello"], [it["short"] for it in first])
    ok("hello's options: what was given, and the defaults", items[1]["env"] == {"GREETING": "hej", "LOUD": "false"}, items[1]["env"])
    ctx = Path(home) / "ctx"
    df = hf.write_context(ctx, items, "mcr.microsoft.com/devcontainers/base:ubuntu", "vscode", "vscode", "vscode")
    text = df.read_text()
    ok("the Dockerfile: from the image, each Feature installed as root in order, its environment set after it, the image's user again",
       text.startswith("FROM mcr.microsoft.com/devcontainers/base:ubuntu\nUSER root\n") and text.index("Feature base-tools") < text.index("Feature hello") < text.index("Feature local-tool")
       and 'ENV TOOLS_HOME="/opt/tools"' in text and text.rstrip().endswith("USER vscode") and "_REMOTE_USER=vscode" in text, text)
    ok("…each Feature's folder beside it, with its options to read", (ctx / "features" / "1" / "install.sh").is_file() and (ctx / "features" / "1" / "huginn-options.env").read_text() == "GREETING=hej\nLOUD=false\n")
    ok("its commands are run in the container before the project's", hf.lifecycle(items) == (["hello --check"], []))
    power = hf.plan({f"{R}/test/features/powerful:2": {}}, base, say=lambda t: None)
    asked = hf.powers(power)
    ok("what a Feature asks of the container is said in words", len(asked) == 1 and "PRIVILEGED" in asked[0] and "SYS_PTRACE" in asked[0] and "target=/var/lib/docker" in asked[0] and "start.sh" in asked[0], asked)
    ex = hf.run_extras(power)
    ok("…and gathered for the run", ex["privileged"] and ex["cap_add"] == ["SYS_PTRACE"] and ex["mounts"] == ["type=volume,source=dind,target=/var/lib/docker"] and ex["entrypoints"] == ["/usr/local/share/start.sh"])

    # ---- starting a project with Features, in the terminal (huginn_container.py up), against the stand-in engine
    proj = base.parent
    (base / "devcontainer.json").write_text(json.dumps({"name": "Hello box", "image": "mcr.microsoft.com/devcontainers/base:ubuntu", "remoteUser": "vscode",
                                                        "features": {f"{R}/test/features/hello:1": {"greeting": "hej"}, f"{R}/test/features/powerful:2": {}},
                                                        "postCreateCommand": "make deps"}))
    cfg = hc.read(proj)
    asks = hc.asks(cfg)
    ok("before the first start, the Features are named, and that their install scripts run inside the image", any("Add Dev Container Features to the image: hello, powerful" in a and "install script" in a and f"fetched from {R}" in a for a in asks), asks)
    line = hc.start_lines("docker", cfg, exists=False, status=Path(home) / "st")[0]
    ok("Code types one line: this file, starting it (where fetching and asking can be seen)", "huginn_container.py up " in line and line.endswith("; echo $? > " + str(Path(home) / "st")), line)
    n = len(log())
    got = hc.up(proj, "docker", ask=lambda q: "n")
    ok("a Feature asking for more (privileged, a mount…) is asked about; No: not started, nothing run", got == 3 and not any(c[0] in ("run", "build") for c in log(n)), log(n))
    n = len(log())
    got = hc.up(proj, "docker", ask=lambda q: "y")
    ran = log(n)
    name = hc.name_for(proj)
    builds = [c for c in ran if c[0] == "build"]
    run = next((c for c in ran if c[0] == "run"), [])
    ok("Yes: the image built with the Features, from Code's own Dockerfile", got == 0 and len(builds) == 1 and builds[0][1:3] == ["-t", name + "-features"] and builds[0][-1].endswith(name + "-features"), ran)
    ok("…run from that image, with what the Feature asked for", run and run[run.index("--entrypoint") + 2] == name + "-features" and "--privileged" in run and "SYS_PTRACE" in run
       and "type=volume,source=dind,target=/var/lib/docker" in run and "/usr/local/share/start.sh" in run[-1], run)
    execs = [c[-1] for c in ran if c[0] == "exec"]
    ok("…then the Feature's own command, then the project's", execs == ["hello --check", "make deps"], execs)
    n = len(log())
    ok("already running: said, and nothing done", hc.up(proj, "docker", ask=lambda q: "y") == 0 and not any(c[0] in ("run", "build", "start") for c in log(n)))

    # ---- a Docker Compose project
    comp = Path(home) / "shop"
    (comp / ".devcontainer").mkdir(parents=True)
    (comp / "docker-compose.yml").write_text("""services:
  app:
    build:
      context: .
      dockerfile: .devcontainer/Dockerfile
    volumes:
      - .:/workspaces/shop:cached
      - /var/run/docker.sock:/var/run/docker.sock
    ports:
      - "127.0.0.1:8000:8000"
  db:
    image: postgres:16
    ports:
      - "5432:5432"
    privileged: true
  cache:
    image: redis:7
    network_mode: host
""")
    (comp / ".devcontainer" / "docker-compose.extend.yml").write_text("services:\n  app:\n    environment:\n      DEBUG: '1'\n")
    (comp / ".devcontainer" / "devcontainer.json").write_text(json.dumps({"name": "Shop", "dockerComposeFile": ["../docker-compose.yml", "docker-compose.extend.yml"], "service": "app",
                                                                          "runServices": ["app", "db"], "workspaceFolder": "/workspaces/${localWorkspaceFolderBasename}", "remoteUser": "dev",
                                                                          "overrideCommand": True, "containerEnv": {"SHOP": "1"}, "postCreateCommand": "pip install -e .", "postStartCommand": "echo up"}))
    cc = hc.read(comp)
    ok("a Compose project is read: its files, the service Code works in, the ones started, the workspace",
       cc["kind"] == "compose" and cc["compose_files"] == [str(comp / "docker-compose.yml"), str(comp / ".devcontainer" / "docker-compose.extend.yml")] and cc["service"] == "app"
       and cc["run_services"] == ["app", "db"] and cc["workspace"] == "/workspaces/shop" and cc["override"] is True, cc)
    ca = hc.asks(cc)
    ok("what Compose will do is said first: the services started, Code's one", ca[0].startswith("Start the project's services with Docker Compose (docker-compose.yml, docker-compose.extend.yml)")
       and "Work in the “app” service, at /workspaces/shop" in ca and "app: built from .devcontainer/Dockerfile in ." in ca and "db: the image postgres:16" in ca, ca)
    ok("…loudly: a port open to the network, Docker's socket shared from outside, a privileged service", "db: open port 5432 TO THE NETWORK (other computers can reach it)" in ca
       and "app: open port 8000 on this computer only" in ca and any("/var/run/docker.sock from OUTSIDE the project (that gives it control of Docker" in a for a in ca)
       and any(a.startswith("db: run PRIVILEGED") for a in ca), ca)
    ok("…and only the services that will run (cache, on the host's network, isn't started)", not any(a.startswith("cache") for a in ca))
    ok("Compose is found with the engine", hc.compose_argv("docker") == ["docker", "compose"])
    box = hc.where("docker", cc)
    ok("the box: Code's service by the name Code gives it, and Compose to stop them all", box["name"] == hc.name_for(comp) and box["compose"][:4] == ["docker", "compose", "-p", hc.name_for(comp)]
       and hc.stop_command(box)[-3:] == ["stop", "-t", "3"] and hc.stop_command(box, True)[-1] == "down", box)
    n = len(log())
    got = hc.up(comp, "docker", ask=lambda q: "y")
    ran = log(n)
    upc = next((c for c in ran if c[:1] == ["compose"] and "up" in c), [])
    over = json.loads(hc.override_path(cc).read_text())["services"]["app"]
    ok("started: Compose up, with the project's files and Code's own over them, the services asked for", got == 0 and upc[-4:] == ["up", "-d", "app", "db"] and str(comp / "docker-compose.yml") in upc
       and upc[upc.index(str(hc.override_path(cc))) - 1] == "-f", ran)
    ok("Code's override: the service named and labelled, its environment, kept alive as overrideCommand asks",
       over["container_name"] == hc.name_for(comp) and over["labels"]["huginn.code.folder"] == str(comp) and over["environment"] == {"SHOP": "1"}
       and over["entrypoint"][0] == "/bin/sh" and over["command"] == [], over)
    ok("…then its commands inside the service, as its user", [c[-1] for c in ran if c[0] == "exec"] == ["pip install -e .", "echo up"]
       and next(c for c in ran if c[0] == "exec")[1:6] == ["-u", "dev", "-w", "/workspaces/shop", hc.name_for(comp)], ran)
    ok("…and Code sees it running", hc.state(box) == "running")
    subprocess.run(hc.stop_command(box), capture_output=True)
    n = len(log())
    ok("stopped and started again: Compose up again, only the every-start command", hc.up(comp, "docker", ask=lambda q: "y") == 0 and [c[-1] for c in log(n) if c[0] == "exec"] == ["echo up"])
    subprocess.run(hc.stop_command(box, True), capture_output=True)
    # with Features: the service is built by Compose first under a name Code gives it, then the Features on top
    dc = json.loads((comp / ".devcontainer" / "devcontainer.json").read_text())
    dc["features"] = {f"{R}/test/features/hello:1": {}}
    (comp / ".devcontainer" / "devcontainer.json").write_text(json.dumps(dc))
    n = len(log())
    got = hc.up(comp, "docker", ask=lambda q: "y")
    ran = log(n)
    first_build = next((c for c in ran if c[:1] == ["compose"] and "build" in c), [])
    feat_build = next((c for c in ran if c[0] == "build"), [])
    upc = next((c for c in ran if c[:1] == ["compose"] and "up" in c), [])
    over = json.loads(hc.override_path(cc).read_text())["services"]["app"]
    ok("Compose with Features: the service built first under Code's name, the Features added on it, then up (built again as needed)", got == 0 and first_build[-2:] == ["build", "app"]
       and feat_build[1:3] == ["-t", hc.name_for(comp) + "-features"] and "--build" in upc and over["image"] == hc.name_for(comp) + "-features" and over["build"]["context"].endswith("-features"), ran)
    df = (Path(over["build"]["context"]) / "Dockerfile").read_text()
    ok("…its Dockerfile from the image Compose built", df.startswith("FROM " + hc.name_for(comp) + "-base\n"), df[:80])

    # ---- Compose not installed: said where to get it; a broken one: said what's wrong
    hc._COMPOSE["podman"] = []
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = hc.up(comp, "podman")
    ok("Compose missing for the engine: not started, and which package adds it is said", code == 6 and "podman-compose" in buf.getvalue(), buf.getvalue())
    bad = Path(home) / "bad"
    (bad / ".devcontainer").mkdir(parents=True)

    def reads(conf):
        (bad / ".devcontainer" / "devcontainer.json").write_text(json.dumps(conf))
        try:
            hc.read(bad)
            return ""
        except ValueError as err:
            return str(err)
    ok("a Compose file that isn't there, or no service named: said", "isn't there" in reads({"dockerComposeFile": "nope.yml", "service": "a"})
       and "names the service" in reads({"dockerComposeFile": "../../shop/docker-compose.yml"}), reads({"dockerComposeFile": "nope.yml", "service": "a"}))


# ---------------------------------------------------------------- a workspace of three folders: two repositories, one not
def git(folder, *args):
    subprocess.run(["git", "-C", str(folder)] + list(args), capture_output=True, check=True)


ws = Path(home) / "ws"
web, api, notes = ws / "web", ws / "api", ws / "notes"
for f in (web, api, notes):
    f.mkdir(parents=True)
for f, files in ((web, {"index.js": "console.log('hi')\n"}), (api, {"main.py": "print('api')\n", "util.py": "x = 1\n"})):
    git(f, "init", "-q", "-b", "main")
    for k, v in files.items():
        (f / k).write_text(v)
    git(f, "add", "-A")
    git(f, "commit", "-q", "-m", "first")
git(api, "switch", "-q", "-c", "feature/login")
(api / "main.py").write_text("print('api')\nprint('login')\n")
(api / "new.py").write_text("y = 2\n")
(notes / "todo.md").write_text("- ship it\n")


def workspace_checks():
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])   # noqa: F841
    import huginn_code as hcode

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
    c = hcode.Code()
    c._client_for = lambda *a, **k: None
    c.openFolder(str(web))
    spin(200)
    c.addFolder(str(api))
    c.addFolder(str(notes))
    spin(300)
    c.refreshGit()
    repos = {r["name"]: r for r in c.repos}
    ok("a workspace's folders and their Git, all at once", set(repos) == {"web", "api", "notes"} and repos["web"]["active"] and repos["web"]["branch"] == "main" and repos["web"]["count"] == 0
       and repos["api"]["branch"] == "feature/login" and repos["api"]["count"] == 2 and not repos["notes"]["isGit"], c.repos)
    tree = {r["path"]: r["git"] for r in c.tree}
    ok("the Files list marks changes in every folder's repository, not only the working one's", tree.get(str(api / "main.py")) == "changed" and tree.get(str(api / "new.py")) == "new"
       and tree.get(str(web / "index.js")) == "", {k: v for k, v in tree.items() if v})
    c.openFile(str(api / "main.py"))
    spin(300)
    i = next(k for k, t in enumerate(c.tabs) if t["name"] == "main.py")
    ok("a file in another folder's repository has its gutter marks", c._docs[i].marks == {1: "add"}, c._docs[i].marks)
    ok("…and opening it made its folder the working one: the panel's Git is its", c.branch == "feature/login" and {ch["path"] for ch in c.changes} == {"main.py", "new.py"}
       and next(r for r in c.repos if r["name"] == "api")["active"])
    c.openFolder(str(web))
    spin(200)
    ok("a click on another folder in the list works in it", c.branch == "main" and next(r for r in c.repos if r["name"] == "web")["active"])


said_qml = []


def ui(engine):
    global failed
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        be.addFolder(str(api))
        be.addFolder(str(notes))
        spin(300)
        be.refreshGit()
        root.setProperty("panel", "git")
        root.setProperty("side", True)
        spin(300)
        rows = [it for it in walk(root.contentItem()) if it.objectName() == "repoRow" and it.isVisible()]
        ok("the Changes panel lists every folder: its branch, and how many changes", len(rows) == 3, len(rows))
        texts = [str(r.property("modelData")) for r in rows]
        ok("…api on feature/login with 2", any("feature/login" in t and "'count': 2" in t for t in texts), texts)
        be.openFolder(str(api))
        spin(300)
        ok("working in api: the panel's branch is its", be.branch == "feature/login")
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        traceback.print_exc()
        failed += 1
    QGuiApplication.instance().quit()


if UI:
    import huginn_app as ha
    from PySide6.QtCore import QTimer, qInstallMessageHandler
    qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "binding loop" in msg.lower()) else None)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(900, lambda: ui(self))
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(web), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:                                       # (the window never came up: a QML error, say)
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

backend_checks()
workspace_checks()
again = subprocess.run([sys.executable, __file__, SRC, "ui"], capture_output=True, text=True)
for line in again.stdout.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
if "passed," not in again.stdout:
    failed += 1
    print("FAIL the window's run ended badly", again.stderr[-800:])
shutil.rmtree(hf.cache_dir(), ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 51 else 0)
