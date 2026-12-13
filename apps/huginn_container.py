"""Dev containers for Code: a project's .devcontainer/devcontainer.json, run with Docker or Podman.

The project's folder is shared into the container at its workspace folder, so the files stay where they are and are
edited here as always. What runs (Run, the Build tab, the debugger, a shell) runs inside the container, and paths
are translated on the way in and on the way out, the same way they are for a folder on another computer.

What is read from devcontainer.json: image, or build (dockerfile, context, args, target); workspaceFolder and
workspaceMount; remoteUser / containerUser; containerEnv and remoteEnv; forwardPorts and appPort (published on this
computer only, 127.0.0.1); mounts; runArgs; init, privileged, capAdd, securityOpt; overrideCommand; and the
commands onCreateCommand, postCreateCommand and postStartCommand.

Docker Compose projects (dockerComposeFile, service, runServices): Compose starts the services; Code works in the one
named, which an override file of Code's own names (so it can be found), labels and, when asked, keeps alive. What the
Compose files do on this computer (ports open to the network, folders shared from outside the project, privileged
services, the host's network) is read from them and said before the first start.

Dev Container Features (huginn_features.py) are added to the image when it's built: fetched, put in order, their
install scripts run inside the image. What a Feature asks of the container beyond that is said in the terminal, and
it starts only if you allow it.

Pure helpers, no Qt: every function here builds a command or reads a file, and the tests call them directly. A
project with Features or Compose is started by this file itself, run in Code's terminal (`up`), so fetching,
building and asking happen where you can see them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ENGINES = ("docker", "podman")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:@-]{0,254}$")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,63})?$")
_ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")


def engine(prefer: str = "") -> str:
    """docker or podman, whichever is installed ("" when neither is)."""
    for name in ([prefer] if prefer in ENGINES else []) + list(ENGINES):
        if shutil.which(name):
            return name
    return ""


def find_config(root) -> Path | None:
    """The project's devcontainer.json: .devcontainer/devcontainer.json, .devcontainer.json, or the first one in a
    folder under .devcontainer/."""
    root = Path(root)
    for rel in (".devcontainer/devcontainer.json", ".devcontainer.json"):
        if (root / rel).is_file():
            return root / rel
    try:
        for sub in sorted((root / ".devcontainer").iterdir()):
            if (sub / "devcontainer.json").is_file():
                return sub / "devcontainer.json"
    except OSError:
        pass
    return None


def _strings(value) -> list:
    return [str(v) for v in value if isinstance(v, (str, int))] if isinstance(value, list) else []


def _commands(value) -> list:
    """A lifecycle command as shell lines: a string is a line, a list is a program and its arguments, an object is
    several of either (run one after another here, not side by side)."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        words = _strings(value)
        return [" ".join(shlex.quote(w) for w in words)] if words else []
    if isinstance(value, dict):
        return [line for v in value.values() for line in _commands(v)]
    return []


def read(root, load=None) -> dict:
    """The container a project asks for, as plain values, or a ValueError saying what Code can't do with it.
    `load` reads JSON with comments (huginn_vscode.load_jsonc)."""
    root = Path(root)
    path = find_config(root)
    if path is None:
        raise ValueError("This project has no .devcontainer/devcontainer.json.")
    if load is None:
        import huginn_vscode
        load = huginn_vscode.load_jsonc
    raw = load(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} couldn't be read.")
    compose = raw.get("dockerComposeFile")
    name = root.name

    def put(text: str) -> str:
        """devcontainer.json's own variables."""
        text = str(text)
        for key, value in (("${localWorkspaceFolder}", str(root)), ("${localWorkspaceFolderBasename}", name),
                           ("${containerWorkspaceFolder}", workspace), ("${containerWorkspaceFolderBasename}", Path(workspace).name)):
            text = text.replace(key, value)
        return text
    workspace = "/" if compose else f"/workspaces/{name}"
    workspace = put(raw.get("workspaceFolder") or workspace) if isinstance(raw.get("workspaceFolder") or "", str) else workspace
    if not workspace.startswith("/"):
        raise ValueError("workspaceFolder must be a full path inside the container.")
    build = raw.get("build") if isinstance(raw.get("build"), dict) else {}
    dockerfile = build.get("dockerfile") or build.get("dockerFile") or raw.get("dockerFile") or ""
    image = raw.get("image") if isinstance(raw.get("image"), str) else ""
    files, service = [], ""
    if compose is not None:
        for f in ([compose] if isinstance(compose, str) else _strings(compose)):
            p = (path.parent / put(f)).resolve()
            if not p.is_file():
                raise ValueError(f"The Compose file {f} isn't there.")
            files.append(str(p))
        if not files:
            raise ValueError("dockerComposeFile names no file.")
        service = raw.get("service")
        if not (isinstance(service, str) and _NAME.match(service)):
            raise ValueError("A Compose dev container names the service Forge works in (\"service\").")
        image, dockerfile = "", ""
    elif not image and not dockerfile:
        raise ValueError(f"{path.name} names neither an image nor a Dockerfile.")
    if image and not _IMAGE.match(image):
        raise ValueError(f"“{image[:60]}” isn't an image name.")
    user = raw.get("remoteUser") or raw.get("containerUser") or ""
    if user and not (isinstance(user, str) and _USER.match(user)):
        raise ValueError("remoteUser isn't a user name.")
    container_user = raw.get("containerUser") if isinstance(raw.get("containerUser"), str) and _USER.match(raw["containerUser"]) else ""
    env = {}
    for block in (raw.get("containerEnv"), raw.get("remoteEnv")):
        if isinstance(block, dict):
            env.update({k: put(v) for k, v in block.items() if isinstance(k, str) and _ENV.match(k) and isinstance(v, (str, int, float))})
    ports = []
    for p in (raw.get("forwardPorts") if isinstance(raw.get("forwardPorts"), list) else []) + (raw.get("appPort") if isinstance(raw.get("appPort"), list) else [raw.get("appPort")]):
        try:
            n = int(str(p).rsplit(":", 1)[-1])
        except (TypeError, ValueError):
            continue
        if 0 < n < 65536 and n not in ports:
            ports.append(n)
    mounts = []
    for m in raw.get("mounts") if isinstance(raw.get("mounts"), list) else []:
        if isinstance(m, dict) and m.get("target"):
            m = ",".join(f"{k}={m[k]}" for k in ("type", "source", "target") if m.get(k)) + (",readonly" if m.get("readonly") else "")
        if isinstance(m, str) and m.strip():
            mounts.append(put(m))
    context = (path.parent / str(build.get("context") or ".")).resolve()
    features = sorted(raw["features"]) if isinstance(raw.get("features"), dict) else []
    return {"file": str(path), "root": str(root), "title": str(raw.get("name") or name)[:80], "image": image,
            "kind": "compose" if compose else "single", "compose_files": files, "service": service,
            "run_services": [x for x in _strings(raw.get("runServices")) if _NAME.match(x)],
            "features_raw": dict(raw["features"]) if isinstance(raw.get("features"), dict) else {},
            "feature_first": _strings(raw.get("overrideFeatureInstallOrder")), "container_user": container_user,
            "dockerfile": str((path.parent / dockerfile).resolve()) if dockerfile else "", "context": str(context),
            "args": {str(k): put(v) for k, v in (build.get("args") if isinstance(build.get("args"), dict) else {}).items() if _ENV.match(str(k)) and isinstance(v, (str, int, float))},
            "target": build.get("target") if isinstance(build.get("target"), str) and _NAME.match(build["target"]) else "",
            "workspace": workspace, "mount": put(raw["workspaceMount"]) if isinstance(raw.get("workspaceMount"), str) and raw["workspaceMount"].strip() else "",
            "user": user, "env": env, "ports": ports, "mounts": mounts, "run_args": [put(a) for a in _strings(raw.get("runArgs"))],
            "init": raw.get("init") is True, "privileged": raw.get("privileged") is True,
            "cap_add": [c for c in _strings(raw.get("capAdd")) if re.fullmatch(r"[A-Za-z_]+", c)], "security_opt": _strings(raw.get("securityOpt")),
            "override": raw.get("overrideCommand") is True if compose else raw.get("overrideCommand") is not False,
            "created": _commands(raw.get("onCreateCommand")) + _commands(raw.get("updateContentCommand")) + _commands(raw.get("postCreateCommand")),
            "started": _commands(raw.get("postStartCommand")), "features": features}


def name_for(root) -> str:
    """The container's name: the folder's, and a few characters of its full path so two folders of one name differ."""
    root = str(Path(root))
    slug = re.sub(r"[^a-z0-9]+", "-", Path(root).name.lower()).strip("-")[:30] or "project"
    return f"huginn-{slug}-{hashlib.sha256(root.encode()).hexdigest()[:8]}"


def image_for(cfg: dict) -> str:
    return cfg["image"] or name_for(cfg["root"]) + "-image"


def asks(cfg: dict) -> list:
    """What starting this container does on this computer, in plain words: shown before the first start, since a
    project's devcontainer.json is somebody else's instructions."""
    if cfg.get("kind") == "compose":
        return compose_asks(cfg) + _feature_asks(cfg)
    out = [f"Build an image from {Path(cfg['dockerfile']).name}" if cfg["dockerfile"] else f"Use the image {cfg['image']}",
           f"Share this folder with it, at {cfg['workspace']}"]
    if cfg["mount"]:
        out.append(f"Its own workspace mount: {cfg['mount']}")
    out += [f"Share: {m}" for m in cfg["mounts"]]
    if cfg["ports"]:
        out.append("Open on this computer only: port" + ("s " if len(cfg["ports"]) > 1 else " ") + ", ".join(str(p) for p in cfg["ports"]))
    if cfg["privileged"]:
        out.append("Run PRIVILEGED: the container can do anything this computer's administrator can")
    if cfg["cap_add"] or cfg["security_opt"]:
        out.append("Extra powers: " + ", ".join(cfg["cap_add"] + cfg["security_opt"]))
    if cfg["run_args"]:
        out.append("Extra options for the engine: " + " ".join(cfg["run_args"]))
    out += [f"Run inside it, once: {c}" for c in cfg["created"]] + [f"Run inside it, at each start: {c}" for c in cfg["started"]]
    return out + _feature_asks(cfg)


def _feature_asks(cfg: dict) -> list:
    if not cfg["features"]:
        return []
    names = ", ".join(re.split(r"[:@]", f.rstrip("/").rsplit("/", 1)[-1])[0] for f in cfg["features"][:8]) + (" and more" if len(cfg["features"]) > 8 else "")
    where = sorted({f.split("/")[0] for f in cfg["features"] if not f.startswith(("./", "../"))})
    return [f"Add Dev Container Features to the image: {names}. Each one's install script runs inside the image, as its administrator"
            + (f" (fetched from {', '.join(where)})" if where else "") + ". Anything more one asks of the container is asked in the terminal first"]


# ---------------------------------------------------------------- Docker Compose
_COMPOSE: dict = {}


def compose_argv(eng: str) -> list:
    """How Compose is run with this engine ([] when it has none): docker compose, docker-compose, podman-compose."""
    if eng in _COMPOSE:
        return list(_COMPOSE[eng])

    def works(argv):
        try:
            return subprocess.run(argv, capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    got = []
    if eng == "docker":
        got = ["docker", "compose"] if works(["docker", "compose", "version"]) else ["docker-compose"] if shutil.which("docker-compose") else []
    elif eng == "podman":
        got = ["podman-compose"] if shutil.which("podman-compose") else ["podman", "compose"] if works(["podman", "compose", "version"]) else []
    _COMPOSE[eng] = got
    return list(got)


def override_path(cfg: dict) -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "containers" / (name_for(cfg["root"]) + ".compose.json")


def compose_base(eng: str, cfg: dict) -> list:
    """Compose, for this project: its own name, and its files (without Code's override)."""
    argv = compose_argv(eng) or ([eng, "compose"] if eng else ["docker", "compose"])
    return argv + ["-p", name_for(cfg["root"])] + [w for f in cfg["compose_files"] for w in ("-f", f)]


def compose_command(eng: str, cfg: dict) -> list:
    return compose_base(eng, cfg) + ["-f", str(override_path(cfg))]


def _long_mount(m: str) -> dict:
    parts = dict(p.split("=", 1) for p in m.split(",") if "=" in p)
    out = {"type": parts.get("type", "bind"), "source": parts.get("source") or parts.get("src", ""), "target": parts.get("target") or parts.get("dst") or parts.get("destination", "")}
    if "readonly" in m.split(",") or parts.get("readonly") == "true":
        out["read_only"] = True
    return out


def compose_override(cfg: dict, image: str = "", context: str = "", extras: dict = None) -> dict:
    """Code's own Compose file, laid over the project's: the service Code works in, named and labelled so it can be
    found, with devcontainer.json's environment, mounts and powers; kept alive when overrideCommand asks; and, with
    Features, built from the Dockerfile that adds them."""
    s = {"container_name": name_for(cfg["root"]), "labels": {"huginn.code.folder": cfg["root"], "devcontainer.local_folder": cfg["root"]}}
    if cfg["env"]:
        s["environment"] = dict(cfg["env"])
    extras = extras or {}
    mounts = cfg["mounts"] + list(extras.get("mounts") or [])
    if mounts:
        s["volumes"] = [_long_mount(m) for m in mounts]
    if cfg["privileged"] or extras.get("privileged"):
        s["privileged"] = True
    caps = cfg["cap_add"] + [c for c in extras.get("cap_add") or [] if c not in cfg["cap_add"]]
    if caps:
        s["cap_add"] = caps
    opts = cfg["security_opt"] + [o for o in extras.get("security_opt") or [] if o not in cfg["security_opt"]]
    if opts:
        s["security_opt"] = opts
    if cfg["init"] or extras.get("init"):
        s["init"] = True
    if cfg["override"]:
        s["entrypoint"] = ["/bin/sh", "-c", "echo Container started; trap 'exit 0' TERM; while sleep 1000; do :; done"]
        s["command"] = []
    if image:
        s["image"] = image
    if context:
        s["build"] = {"context": context, "dockerfile": "Dockerfile"}
    return {"services": {cfg["service"]: s}}


def compose_info(cfg: dict):
    """The Compose files' services, merged as Compose merges them ({name: its settings}); None when they can't be read."""
    try:
        import yaml
    except ImportError:
        return None
    services = {}
    for f in cfg["compose_files"]:
        try:
            doc = yaml.safe_load(Path(f).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return None
        for name, spec in (doc.get("services") or {}).items() if isinstance(doc, dict) else ():
            if isinstance(spec, dict):
                into = services.setdefault(str(name), {"_dir": str(Path(f).parent)})
                for k, v in spec.items():
                    if k in ("ports", "volumes", "cap_add", "devices") and isinstance(v, list):
                        into[k] = into.get(k, []) + v
                    else:
                        into[k] = v
    return services


def _ports(spec: dict) -> list:
    """[(port here, open to the network?)] a service publishes."""
    out = []
    for p in spec.get("ports") or []:
        if isinstance(p, dict):
            host, ip = p.get("published"), str(p.get("host_ip") or "")
        else:
            bits = str(p).split("/")[0].rsplit(":", 2)
            if len(bits) == 1:
                continue                                      # (a container port alone: Compose picks one here, on all addresses)
            host, ip = (bits[-2], bits[0]) if len(bits) == 3 else (bits[0], "")
        if host:
            out.append((str(host), ip.strip("[]") not in ("127.0.0.1", "localhost", "::1")))
    return out


def compose_asks(cfg: dict) -> list:
    root = Path(cfg["root"])
    names = ", ".join(Path(f).name for f in cfg["compose_files"])
    out = [f"Start the project's services with Docker Compose ({names})", f"Work in the “{cfg['service']}” service, at {cfg['workspace']}"]
    info = compose_info(cfg)
    if info is None:
        return out + ["The Compose files couldn't be read here, so what they do isn't listed: read them before starting"]
    wanted = [cfg["service"]] + [s for s in cfg["run_services"] if s != cfg["service"]] if cfg["run_services"] else list(info)
    for name in wanted:
        spec = info.get(name)
        if spec is None:
            out.append(f"{name}: not in the Compose files")
            continue
        b = spec.get("build")
        if b:
            ctx = b if isinstance(b, str) else b.get("context", ".") if isinstance(b, dict) else "."
            dfile = b.get("dockerfile", "Dockerfile") if isinstance(b, dict) else "Dockerfile"
            out.append(f"{name}: built from {dfile} in {ctx}")
        elif spec.get("image"):
            out.append(f"{name}: the image {spec['image']}")
        for port, wide in _ports(spec):
            out.append(f"{name}: open port {port} TO THE NETWORK (other computers can reach it)" if wide else f"{name}: open port {port} on this computer only")
        for v in spec.get("volumes") or []:
            src = v.get("source", "") if isinstance(v, dict) else str(v).split(":")[0] if ":" in str(v) else ""
            if not src or not src.startswith(("/", ".", "~")):
                continue                                      # (a named volume: Compose's own storage)
            real = (Path(spec["_dir"]) / os.path.expanduser(src)).resolve()
            if real == root or root in real.parents:
                continue                                      # (the project's own files)
            loud = " (that gives it control of Docker on this computer)" if real.name in ("docker.sock", "podman.sock") else ""
            shown = os.path.expanduser(src) if src.startswith(("/", "~")) else str(real)     # (as the file says it, when that's a full path)
            out.append(f"{name}: share {shown} from OUTSIDE the project{loud}")
        if spec.get("privileged") is True:
            out.append(f"{name}: run PRIVILEGED (it can do anything this computer's administrator can)")
        if spec.get("network_mode") == "host":
            out.append(f"{name}: use this computer's network directly")
        if spec.get("pid") == "host":
            out.append(f"{name}: see every program running on this computer")
        if spec.get("cap_add"):
            out.append(f"{name}: extra powers: " + ", ".join(str(c) for c in spec["cap_add"]))
        if spec.get("devices"):
            out.append(f"{name}: use this computer's devices: " + ", ".join(str(d).split(":")[0] for d in spec["devices"]))
    if cfg["privileged"] or cfg["cap_add"] or cfg["mounts"]:
        out.append("devcontainer.json adds: " + ", ".join((["PRIVILEGED"] if cfg["privileged"] else []) + cfg["cap_add"] + [f"share {m}" for m in cfg["mounts"]]))
    out += [f"Run inside it, once: {c}" for c in cfg["created"]] + [f"Run inside it, at each start: {c}" for c in cfg["started"]]
    return out


def build_command(eng: str, cfg: dict) -> list:
    """The image, built from the project's Dockerfile ([] when it names an image instead)."""
    if not cfg["dockerfile"]:
        return []
    cmd = [eng, "build", "-t", image_for(cfg), "-f", cfg["dockerfile"]]
    for k, v in cfg["args"].items():
        cmd += ["--build-arg", f"{k}={v}"]
    if cfg["target"]:
        cmd += ["--target", cfg["target"]]
    return cmd + [cfg["context"]]


def run_command(eng: str, cfg: dict, rootless: bool = None, image: str = "", extras: dict = None) -> list:
    """The container, started in the background and kept alive, with the project's folder shared into it. With
    Features: their image, and what they ask of the container (`extras`, from huginn_features.run_extras)."""
    if rootless is None:
        rootless = os.geteuid() != 0
    extras = extras or {}
    image = image or image_for(cfg)
    cmd = [eng, "run", "-d", "--name", name_for(cfg["root"]), "--label", "huginn.code.folder=" + cfg["root"], "--label", "devcontainer.local_folder=" + cfg["root"]]
    cmd += ["--mount", cfg["mount"]] if cfg["mount"] else ["-v", f"{cfg['root']}:{cfg['workspace']}"]
    cmd += ["-w", cfg["workspace"]]
    for m in cfg["mounts"] + [m for m in extras.get("mounts") or [] if m not in cfg["mounts"]]:
        cmd += ["--mount", m]
    for p in cfg["ports"]:
        cmd += ["-p", f"127.0.0.1:{p}:{p}"]
    for k, v in cfg["env"].items():
        cmd += ["-e", f"{k}={v}"]
    if cfg["init"] or extras.get("init"):
        cmd.append("--init")
    if cfg["privileged"] or extras.get("privileged"):
        cmd.append("--privileged")
    for c in cfg["cap_add"] + [c for c in extras.get("cap_add") or [] if c not in cfg["cap_add"]]:
        cmd += ["--cap-add", c]
    for s in cfg["security_opt"] + [s for s in extras.get("security_opt") or [] if s not in cfg["security_opt"]]:
        cmd += ["--security-opt", s]
    if eng == "podman" and rootless:
        cmd.append("--userns=keep-id")                               # your own files stay your own, seen from inside (Podman run by root has no such mode)
    cmd += cfg["run_args"]
    keep = "echo Container started; trap 'exit 0' TERM; while sleep 1 & wait $!; do :; done"
    entry = [e for e in extras.get("entrypoints") or []]
    if entry:                                                 # a Feature's own starting program runs first, then what would have
        keep = " ; ".join(entry) + " ; " + keep if cfg["override"] else " ; ".join(entry) + ' ; exec "$@"'
        cmd += ["--entrypoint", "/bin/sh", image, "-c", keep] + ([] if cfg["override"] else ["huginn"])
    elif cfg["override"]:
        cmd += ["--entrypoint", "/bin/sh", image, "-c", keep]
    else:
        cmd.append(image)
    return cmd


def where(eng: str, cfg: dict) -> dict:
    """What Code remembers about a started container (what the rest of this file calls `box`). For Compose, the
    service Code works in (named by Code's override file), and how to stop all of them."""
    box = {"engine": eng, "name": name_for(cfg["root"]), "workspace": cfg["workspace"], "user": cfg["user"], "root": cfg["root"],
           "spec": cfg["title"], "label": cfg["title"], "env": dict(cfg.get("env") or {})}
    if cfg.get("kind") == "compose":
        box["compose"] = compose_command(eng, cfg)
    return box


def exec_argv(box: dict, argv: list, cwd: str = "", tty: bool = False, stdin: bool = True) -> list:
    cmd = [box["engine"], "exec"] + (["-it"] if tty else ["-i"] if stdin else [])
    if box.get("user"):
        cmd += ["-u", box["user"]]
    return cmd + ["-w", cwd or box["workspace"], box["name"]] + list(argv)


def status_file(root) -> Path:
    """Where the line typed into the terminal leaves how it ended (0: the container is up), for Code to read."""
    import os
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "containers" / (name_for(root) + ".status")


def start_lines(eng: str, cfg: dict, exists: bool, status=None) -> list:
    """The lines typed into Code's terminal to bring the container up: build, run (or start again), and the
    project's own commands inside it. With `status` (a file), how it all ended is written there, so Code knows a
    failed build from one still going."""
    q = lambda argv: " ".join(shlex.quote(a) for a in argv)          # noqa: E731
    box, lines = where(eng, cfg), []
    if cfg.get("kind") == "compose" or cfg.get("features"):    # (started by this file itself, in the terminal: see `up`)
        line = q([sys.executable, str(Path(__file__).resolve()), "up", cfg["root"], "--engine", eng])
        if status is not None:
            line += f"; echo $? > {shlex.quote(str(status))}"
        return [line]
    if exists:
        lines.append(q([eng, "start", box["name"]]))
    else:
        if cfg["dockerfile"]:
            lines.append(q(build_command(eng, cfg)))
        lines.append(q(run_command(eng, cfg)))
        lines += [q(exec_argv(box, ["sh", "-c", c], stdin=False)) for c in cfg["created"]]
    lines += [q(exec_argv(box, ["sh", "-c", c], stdin=False)) for c in cfg["started"]]
    line = " && ".join(lines) + " && echo 'The container is ready.'"
    if status is not None:
        line += f"; echo $? > {shlex.quote(str(status))}"
    return [line]


def state(box_or_eng, name: str = "") -> str:
    """"running", "stopped", or "" when there is no such container (or no engine answering)."""
    eng, name = (box_or_eng["engine"], box_or_eng["name"]) if isinstance(box_or_eng, dict) else (box_or_eng, name)
    try:
        done = subprocess.run([eng, "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    if done.returncode != 0:
        return ""
    return "running" if done.stdout.strip() == "true" else "stopped"


def stop_command(box: dict, remove: bool = False) -> list:
    if box.get("compose"):
        return box["compose"] + (["down"] if remove else ["stop", "-t", "3"])
    return [box["engine"], "rm", "-f", box["name"]] if remove else [box["engine"], "stop", "-t", "3", box["name"]]


# ---- the same doors huginn_remote has, so Run, Build and the debugger treat a container like another computer
def to_remote(box: dict, mount, local: str) -> str:
    """A path in the project, as the container sees it."""
    mount, base = str(mount).rstrip("/"), box["workspace"].rstrip("/") or "/"
    if local == mount:
        return base
    return (base.rstrip("/") + "/" + local[len(mount) + 1:]) if local.startswith(mount + "/") else local


def to_local(box: dict, mount, there: str) -> str:
    """A path inside the container, as it is here ("" when it is outside the shared folder)."""
    mount, base = str(mount).rstrip("/"), box["workspace"].rstrip("/") or "/"
    if there == base:
        return mount
    prefix = "/" if base == "/" else base + "/"
    return f"{mount}/{there[len(prefix):]}" if there.startswith(prefix) else ""


def wrap(box: dict, command: str, cwd: str = "", tty: bool = False, mount=None) -> str:
    """A command as it is run inside the container, with this computer's paths turned into the container's."""
    if mount is not None:
        m, base = str(mount).rstrip("/"), box["workspace"].rstrip("/") or "/"
        command = re.sub(re.escape(m) + r"(?![A-Za-z0-9._-])", lambda _: base, command.replace(m + "/", base.rstrip("/") + "/"))
    return " ".join(shlex.quote(a) for a in exec_argv(box, ["sh", "-c", command], cwd, tty, stdin=tty))


def adapter_argv(box: dict, argv: list, cwd: str = "") -> list:
    """A debug adapter run inside the container, its conversation carried by the engine's exec."""
    return exec_argv(box, argv, cwd)


def probe(box: dict, command: str, timeout: int = 15) -> tuple:
    try:
        done = subprocess.run(exec_argv(box, ["sh", "-c", command], stdin=False), capture_output=True, text=True, timeout=timeout)
        return done.returncode, (done.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return 255, ""


def shell_command(box: dict) -> str:
    return " ".join(shlex.quote(a) for a in exec_argv(box, ["sh", "-c", "command -v bash >/dev/null && exec bash -l || exec sh"], tty=True))


def describe(box: dict) -> str:
    return json.dumps({k: box[k] for k in ("engine", "name", "workspace")})


# ---------------------------------------------------------------- starting a project with Features or Compose (in the terminal)
def _run(argv: list, quiet: bool = False) -> int:
    if not quiet:
        print("$ " + " ".join(shlex.quote(a) for a in argv), flush=True)
    try:
        return subprocess.run(argv).returncode
    except OSError as err:
        print(f"Couldn't run {argv[0]}: {err.strerror or err}", flush=True)
        return 127


def _image_user(eng: str, image: str) -> str:
    """The user an image runs as ("" when it says none, or can't be asked)."""
    for attempt in (0, 1):
        try:
            got = subprocess.run([eng, "image", "inspect", "-f", "{{.Config.User}}", image], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return ""
        if got.returncode == 0:
            user = got.stdout.strip().split(":")[0]
            return user if _USER.match(user or "-") else ""
        if attempt == 0 and _run([eng, "pull", image]) != 0:
            return ""
    return ""


def _features(eng: str, cfg: dict, base: str, ask=input) -> tuple:
    """Fetch the Features, ask about what they want of the container, and build the image with them.
    -> (the image, run extras, their once-only commands, their every-start ones); raises SystemExit with a code."""
    import huginn_features as hf
    try:
        items = hf.plan(cfg["features_raw"], Path(cfg["file"]).parent, cfg["feature_first"], say=lambda t: print(t, flush=True))
    except hf.FeatureError as err:
        print(f"Not started: {err}", flush=True)
        raise SystemExit(4)
    print("Features, in the order they go in: " + ", ".join(it["short"] + (f" ({it['why']})" if it["why"] else "") for it in items), flush=True)
    wants = hf.powers(items)
    if wants:
        print("\nThe Features ask more of the container than the image:", flush=True)
        for w in wants:
            print("  • " + w, flush=True)
        try:
            yes = ask("Allow this? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            yes = False
        if not yes:
            print("Not started.", flush=True)
            raise SystemExit(3)
    user = _image_user(eng, base)
    ctx = status_file(cfg["root"]).parent / (name_for(cfg["root"]) + "-features")
    hf.write_context(ctx, items, base, cfg["container_user"] or user or "root", cfg["user"] or cfg["container_user"] or user or "root", user or "root")
    image = name_for(cfg["root"]) + "-features"
    if _run([eng, "build", "-t", image, "-f", str(ctx / "Dockerfile"), str(ctx)]) != 0:
        raise SystemExit(5)
    once, each = hf.lifecycle(items)
    return image, hf.run_extras(items), once, each


def up(root, eng: str, ask=input) -> int:
    """Bring the project's container up, in the terminal: Features fetched and added, Compose's services started,
    the project's own commands run inside. 0 when it's ready."""
    try:
        cfg = read(root)
    except ValueError as err:
        print(err, flush=True)
        return 2
    box = where(eng, cfg)
    now = state(box)
    if now == "running":
        print("The container is already running.", flush=True)
        return 0
    once, each = [], []
    try:
        if cfg["kind"] == "compose":
            if not compose_argv(eng):
                print(f"This project starts with Docker Compose, which isn't installed for {eng} (the {'docker-compose-v2' if eng == 'docker' else 'podman-compose'} package).", flush=True)
                return 6
            image = context = ""
            extras = None
            if cfg["features"]:
                info = compose_info(cfg) or {}
                spec = info.get(cfg["service"], {})
                if spec.get("build"):                         # (built by Compose first, under a name Code gives it)
                    base = name_for(cfg["root"]) + "-base"
                    first = override_path(cfg).with_name(name_for(cfg["root"]) + ".base.json")
                    first.parent.mkdir(parents=True, exist_ok=True)
                    first.write_text(json.dumps({"services": {cfg["service"]: {"image": base}}}, indent=2))
                    if _run(compose_base(eng, cfg) + ["-f", str(first), "build", cfg["service"]]) != 0:
                        return 5
                elif spec.get("image"):
                    base = str(spec["image"])
                else:
                    print(f"The service “{cfg['service']}” has neither an image nor a build in the Compose files.", flush=True)
                    return 2
                image, extras, once, each = _features(eng, cfg, base, ask)
                context = str(status_file(cfg["root"]).parent / (name_for(cfg["root"]) + "-features"))
            path = override_path(cfg)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(compose_override(cfg, image, context, extras), indent=2))
            services = ([cfg["service"]] + [s for s in cfg["run_services"] if s != cfg["service"]]) if cfg["run_services"] else []
            if _run(compose_command(eng, cfg) + ["up", "-d"] + (["--build"] if cfg["features"] else []) + services) != 0:
                return 1
        elif now == "stopped":
            if _run([eng, "start", box["name"]]) != 0:
                return 1
        else:
            if cfg["dockerfile"] and _run(build_command(eng, cfg)) != 0:
                return 5
            image, extras = "", None
            if cfg["features"]:
                image, extras, once, each = _features(eng, cfg, image_for(cfg), ask)
            if _run(run_command(eng, cfg, image=image, extras=extras)) != 0:
                return 1
    except SystemExit as stop:
        return int(stop.code or 1)
    first_time = now == ""
    for c in (once + cfg["created"] if first_time else []) + each + cfg["started"]:
        if _run(exec_argv(box, ["sh", "-c", c], stdin=False)) != 0:
            return 1
    print("The container is ready.", flush=True)
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "up":
        engine_name = sys.argv[sys.argv.index("--engine") + 1] if "--engine" in sys.argv else engine()
        sys.exit(up(sys.argv[2], engine_name))
    sys.exit("usage: huginn_container.py up <folder> [--engine docker|podman]")
