"""Dev Container Features, for Code's dev containers: the extra tools a devcontainer.json names under "features"
(ghcr.io/devcontainers/features/node:1, a folder of the project's own, a .tgz), put into the container's image when it
is built, as Visual Studio Code does.

A Feature is a folder holding devcontainer-feature.json (its id, options and what it needs from the container) and
install.sh, which the image build runs as root with the options as environment variables. They are fetched from an
OCI registry (anonymously, as the registry allows; a blob is checked against its digest before it's unpacked), from an
https address, or taken from a folder beside devcontainer.json. Unpacking takes plain files and folders only: no links,
nothing outside its own folder. They're kept, by digest, under ~/.cache/huginn/features.

Order: what a Feature dependsOn comes before it (fetched too, if not named), installsAfter is followed among the ones
named, and devcontainer.json's overrideFeatureInstallOrder goes first. What a Feature asks of the container (privileged,
extra capabilities, security options, mounts, an init process, an entrypoint) is gathered for the run, and said."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shlex
import shutil
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MANIFEST = "application/vnd.oci.image.manifest.v1+json"
_REF = re.compile(r"^(?P<registry>[a-z0-9.-]+(?::\d+)?)/(?P<repo>[a-z0-9._/-]+?)(?::(?P<tag>[A-Za-z0-9._-]+)|@(?P<digest>sha256:[0-9a-f]{64}))?$")


class FeatureError(Exception):
    """Said to the person, in words."""


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "features"


def parse_ref(ref: str, base: Path | None = None) -> dict:
    """What kind of Feature a devcontainer.json names: {"kind": "oci"|"tarball"|"local", "id": its name without a version,
    "short": its last part, …}. Raises FeatureError."""
    ref = str(ref).strip()
    if ref.startswith(("./", "../")):
        if base is None:
            raise FeatureError(f"{ref}: a Feature in a folder is named from devcontainer.json's own folder.")
        folder = (base / ref).resolve()
        if not (folder == base.resolve() or base.resolve() in folder.parents):
            raise FeatureError(f"{ref}: a Feature's folder must be inside .devcontainer.")
        return {"kind": "local", "ref": ref, "id": ref.rstrip("/"), "short": folder.name, "path": str(folder)}
    if ref.startswith("https://"):
        if not re.search(r"\.(tgz|tar\.gz|tar)$", urllib.parse.urlparse(ref).path):
            raise FeatureError(f"{ref}: a Feature at an address is a .tgz file.")
        short = re.sub(r"^devcontainer-feature-|\.(tgz|tar\.gz|tar)$", "", Path(urllib.parse.urlparse(ref).path).name)
        return {"kind": "tarball", "ref": ref, "id": ref, "short": short, "url": ref}
    m = _REF.match(ref)
    if not m:
        raise FeatureError(f"“{ref[:80]}” isn't a Feature's name (like ghcr.io/devcontainers/features/node:1).")
    repo = m.group("repo")
    return {"kind": "oci", "ref": ref, "id": f"{m.group('registry')}/{repo}", "short": repo.rsplit("/", 1)[-1], "registry": m.group("registry"),
            "repo": repo, "tag": m.group("tag") or ("" if m.group("digest") else "latest"), "digest": m.group("digest") or ""}


def _key(ref: str) -> str:
    """A Feature's name without its version, for comparing (installsAfter and the order override use these)."""
    ref = str(ref).strip()
    m = _REF.match(ref)
    return f"{m.group('registry')}/{m.group('repo')}" if m else ref.rstrip("/")


# ---------------------------------------------------------------- fetching
class _KeepAuthHere(urllib.request.HTTPRedirectHandler):
    """A registry's blobs are often served from another host: the token isn't sent there."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


_opener = urllib.request.build_opener(_KeepAuthHere())


def _get(url: str, headers: dict = None, limit: int = 64 << 20, timeout: int = 60) -> tuple:
    req = urllib.request.Request(url, headers=dict(headers or {}, **{"User-Agent": "Huginn-Code"}))
    with _opener.open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        if len(data) > limit:
            raise FeatureError(f"{url}: more than {limit >> 20} MB; not a Feature.")
        return data, dict(r.headers)


def _scheme(registry: str) -> str:
    """https, except for a registry on this computer (as Docker treats them)."""
    host = registry.split(":")[0]
    return "http" if host in ("localhost", "127.0.0.1") else "https"


def _token(challenge: str) -> str:
    """An anonymous pull token, from a registry's Bearer challenge."""
    parts = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    realm = parts.pop("realm", "")
    if not realm.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise FeatureError("The registry asked to sign in somewhere Forge won't go.")
    data, _ = _get(realm + "?" + urllib.parse.urlencode(parts), limit=1 << 20)
    got = json.loads(data)
    return got.get("token") or got.get("access_token") or ""


def _registry_get(ref: dict, path: str, accept: str = "", token: list = None) -> bytes:
    url = f"{_scheme(ref['registry'])}://{ref['registry']}/v2/{ref['repo']}/{path}"
    for attempt in (0, 1):
        headers = {"Accept": accept} if accept else {}
        if token and token[0]:
            headers["Authorization"] = "Bearer " + token[0]
        try:
            return _get(url, headers)[0]
        except urllib.error.HTTPError as err:
            if err.code == 401 and attempt == 0 and token is not None:
                token[0] = _token(err.headers.get("WWW-Authenticate", ""))
                continue
            if err.code == 404:
                raise FeatureError(f"{ref['ref']}: the registry has no such Feature.")
            if err.code in (401, 403):
                raise FeatureError(f"{ref['ref']}: the registry wants a sign-in for it (Forge fetches public Features only).")
            raise FeatureError(f"{ref['ref']}: the registry said {err.code}.")
        except (urllib.error.URLError, OSError) as err:
            raise FeatureError(f"{ref['ref']}: couldn't reach {ref['registry']} ({getattr(err, 'reason', err)}).")
    raise FeatureError(f"{ref['ref']}: the registry wouldn't let Forge in.")


def _unpack(data: bytes, into: Path) -> None:
    """A Feature's tar, into a folder: plain files and folders only, nothing outside it."""
    tmp = into.with_name(into.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            for m in tar.getmembers():
                name = m.name
                while name.startswith("./"):
                    name = name[2:]
                if name in ("", "."):
                    continue
                parts = Path(name).parts
                if m.name.startswith("/") or ".." in parts:
                    raise FeatureError(f"It holds a file outside its own folder ({m.name[:60]}): not unpacked.")
                if m.isdir():
                    (tmp / name).mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    (tmp / name).parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(m) as src, open(tmp / name, "wb") as out:
                        shutil.copyfileobj(src, out)
                    os.chmod(tmp / name, 0o755 if m.mode & 0o111 else 0o644)
                else:
                    raise FeatureError(f"It holds a link or a device ({m.name[:60]}): not unpacked.")
    except tarfile.TarError as err:
        shutil.rmtree(tmp, ignore_errors=True)
        raise FeatureError(f"It isn't a readable .tgz ({err}).")
    except FeatureError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if not (tmp / "devcontainer-feature.json").is_file() or not (tmp / "install.sh").is_file():
        shutil.rmtree(tmp, ignore_errors=True)
        raise FeatureError("It has no devcontainer-feature.json and install.sh: not a Feature.")
    shutil.rmtree(into, ignore_errors=True)
    tmp.rename(into)


def fetch(ref: dict, say=print) -> Path:
    """The Feature's folder, fetched (or found in the cache)."""
    if ref["kind"] == "local":
        folder = Path(ref["path"])
        if not (folder / "devcontainer-feature.json").is_file() or not (folder / "install.sh").is_file():
            raise FeatureError(f"{ref['ref']}: no devcontainer-feature.json and install.sh there.")
        return folder
    cache = cache_dir()
    if ref["kind"] == "tarball":
        say(f"Fetching the Feature {ref['short']} from {urllib.parse.urlparse(ref['url']).netloc}…")
        try:
            data, _ = _get(ref["url"])
        except (urllib.error.URLError, OSError) as err:
            raise FeatureError(f"{ref['ref']}: couldn't fetch it ({getattr(err, 'reason', err)}).")
        into = cache / ("tgz-" + hashlib.sha256(data).hexdigest())
        if not (into / "install.sh").is_file():
            _unpack(data, into)
        return into
    token = [""]
    say(f"Fetching the Feature {ref['short']} ({ref['ref']})…")
    manifest = json.loads(_registry_get(ref, f"manifests/{ref['digest'] or ref['tag']}", MANIFEST, token))
    layers = [layer for layer in manifest.get("layers", []) if isinstance(layer, dict) and str(layer.get("digest", "")).startswith("sha256:")]
    if not layers:
        raise FeatureError(f"{ref['ref']}: the registry's entry isn't a Feature.")
    digest = layers[0]["digest"]
    into = cache / digest.replace(":", "-")
    if (into / "install.sh").is_file():
        return into                                           # (already here: a digest names exactly one thing)
    data = _registry_get(ref, f"blobs/{digest}", "", token)
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise FeatureError(f"{ref['ref']}: what came isn't what the registry said it is (its digest differs). Not used.")
    _unpack(data, into)
    return into


# ---------------------------------------------------------------- what a Feature is, and how it's installed
def metadata(folder: Path) -> dict:
    try:
        meta = json.loads((Path(folder) / "devcontainer-feature.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise FeatureError(f"{Path(folder).name}: its devcontainer-feature.json can't be read.")
    if not isinstance(meta, dict):
        raise FeatureError(f"{Path(folder).name}: its devcontainer-feature.json isn't an object.")
    return meta


def env_name(option: str) -> str:
    """An option's environment variable, as the spec makes it."""
    return re.sub(r"^[\d_]+", "_", re.sub(r"[^\w]", "_", option)).upper()


def options_for(meta: dict, given) -> dict:
    """{VARIABLE: value} for install.sh: the Feature's defaults, with what devcontainer.json gave (a string alone is its
    version; true takes the defaults)."""
    if isinstance(given, str):
        given = {"version": given}
    elif not isinstance(given, dict):
        given = {}
    out = {}
    opts = meta.get("options") if isinstance(meta.get("options"), dict) else {}
    for name, spec in opts.items():
        value = given.get(name, spec.get("default", "") if isinstance(spec, dict) else "")
        out[env_name(name)] = "true" if value is True else "false" if value is False else str(value)
    for name, value in given.items():                         # (options it doesn't list are passed on too, as VS Code does)
        if name not in opts and isinstance(name, str):
            out[env_name(name)] = "true" if value is True else "false" if value is False else str(value)
    return out


_POWERS = ("privileged", "init", "capAdd", "securityOpt", "mounts", "entrypoint")


def plan(features: dict, devcontainer_dir: Path, order_first: list = None, say=print) -> list:
    """Every Feature to install, fetched, in order: [{"ref", "id", "short", "folder", "meta", "env"}]. `features` is
    devcontainer.json's "features" object."""
    items, seen = [], {}

    def add(ref_text: str, given, why: str = "") -> None:
        key = _key(ref_text)
        if key in seen:
            return
        ref = parse_ref(ref_text, devcontainer_dir)
        folder = fetch(ref, say)
        meta = metadata(folder)
        seen[key] = item = {"ref": ref_text, "id": key, "short": str(meta.get("id") or ref["short"]), "name": str(meta.get("name") or meta.get("id") or ref["short"]),
                            "folder": str(folder), "meta": meta, "env": options_for(meta, given), "why": why}
        deps = meta.get("dependsOn") if isinstance(meta.get("dependsOn"), dict) else {}
        item["deps"] = [_key(d) for d in deps]
        for dep, dep_given in deps.items():
            add(dep, dep_given, f"needed by {item['short']}")
        items.append(item)

    for ref_text, given in (features or {}).items():
        add(ref_text, given)
    return order(items, order_first or [])


def order(items: list, first: list) -> list:
    """dependsOn before (always), installsAfter before (among these), the override's first; else as named."""
    keys = {it["id"]: it for it in items}
    rank = {_key(k): n for n, k in enumerate(first)}
    after = {}
    for it in items:                                          # (the override outranks installsAfter, never dependsOn)
        soft = [_key(a) for a in (it["meta"].get("installsAfter") or []) if isinstance(a, str)] if it["id"] not in rank else []
        after[it["id"]] = {k for k in it.get("deps", []) + soft if k in keys and k != it["id"]}
    named = {it["id"]: n for n, it in enumerate(items)}
    out, done = [], set()
    while len(out) < len(items):
        ready = [it for it in items if it["id"] not in done and after[it["id"]] <= done]
        if not ready:                                         # (a loop: the rest as they come)
            ready = [it for it in items if it["id"] not in done]
        nxt = min(ready, key=lambda it: (rank.get(it["id"], len(rank)), named[it["id"]]))
        out.append(nxt)
        done.add(nxt["id"])
    return out


def powers(items: list) -> list:
    """What the Features ask of the container beyond the image, in words (for the person to allow first)."""
    out = []
    for it in items:
        m, said = it["meta"], []
        if m.get("privileged") is True:
            said.append("to run PRIVILEGED (it can do anything this computer's administrator can)")
        if isinstance(m.get("capAdd"), list) and m["capAdd"]:
            said.append("extra powers: " + ", ".join(str(c) for c in m["capAdd"]))
        if isinstance(m.get("securityOpt"), list) and m["securityOpt"]:
            said.append("security options: " + ", ".join(str(c) for c in m["securityOpt"]))
        for mount in m.get("mounts") if isinstance(m.get("mounts"), list) else []:
            said.append("to share " + (mount if isinstance(mount, str) else ",".join(f"{k}={v}" for k, v in mount.items())))
        if isinstance(m.get("entrypoint"), str) and m["entrypoint"]:
            said.append("to start with its own program: " + m["entrypoint"])
        if said:
            out.append(f"{it['short']} asks " + "; ".join(said))
    return out


def run_extras(items: list) -> dict:
    """What the Features add to the container's run: {"privileged", "init", "cap_add", "security_opt", "mounts", "entrypoint"}."""
    out = {"privileged": False, "init": False, "cap_add": [], "security_opt": [], "mounts": [], "entrypoints": []}
    for it in items:
        m = it["meta"]
        out["privileged"] |= m.get("privileged") is True
        out["init"] |= m.get("init") is True
        out["cap_add"] += [c for c in (m.get("capAdd") or []) if isinstance(c, str) and re.fullmatch(r"[A-Za-z_]+", c) and c not in out["cap_add"]]
        out["security_opt"] += [s for s in (m.get("securityOpt") or []) if isinstance(s, str) and s not in out["security_opt"]]
        for mount in m.get("mounts") if isinstance(m.get("mounts"), list) else []:
            if isinstance(mount, dict) and mount.get("target"):
                mount = ",".join(f"{k}={mount[k]}" for k in ("type", "source", "target") if mount.get(k))
            if isinstance(mount, str) and mount.strip():
                out["mounts"].append(mount)
        if isinstance(m.get("entrypoint"), str) and m["entrypoint"].strip():
            out["entrypoints"].append(m["entrypoint"])
    return out


def lifecycle(items: list) -> tuple:
    """The Features' own commands: (once, at each start), run before the project's."""
    from huginn_container import _commands
    once, each = [], []
    for it in items:
        m = it["meta"]
        once += _commands(m.get("onCreateCommand")) + _commands(m.get("updateContentCommand")) + _commands(m.get("postCreateCommand"))
        each += _commands(m.get("postStartCommand"))
    return once, each


def dockerfile(base: str, items: list, container_user: str, remote_user: str, final_user: str) -> str:
    """The Dockerfile that adds the Features to `base` (its context: the folder `write_context` makes)."""
    lines = [f"FROM {base}", "USER root",
             "COPY features/ /tmp/huginn-features/",
             'RUN set -e; f=/tmp/huginn-features/builtin.env; '
             f'echo "_CONTAINER_USER={container_user}" > $f; echo "_REMOTE_USER={remote_user}" >> $f; '
             f'echo "_CONTAINER_USER_HOME=$(getent passwd {container_user} | cut -d: -f6)" >> $f; '
             f'echo "_REMOTE_USER_HOME=$(getent passwd {remote_user} | cut -d: -f6)" >> $f']
    for n, it in enumerate(items):
        lines.append(f"RUN set -e; cd /tmp/huginn-features/{n}; set -a; . ../builtin.env; . ./huginn-options.env; set +a; "
                     f"chmod +x install.sh; echo 'Feature {re.sub(r'[^A-Za-z0-9_.-]', '_', it['short'])}: installing'; ./install.sh")   # (a folder's name could hold a quote)
        env = it["meta"].get("containerEnv") if isinstance(it["meta"].get("containerEnv"), dict) else {}
        for k, v in env.items():
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k)) and isinstance(v, (str, int, float)):
                lines.append(f"ENV {k}={json.dumps(str(v))}")
    lines += ["RUN rm -rf /tmp/huginn-features", f"USER {final_user or 'root'}"]
    return "\n".join(lines) + "\n"


def write_context(ctx: Path, items: list, base: str, container_user: str, remote_user: str, final_user: str) -> Path:
    """The build context for adding the Features: each one's folder (with its options as an env file) and the
    Dockerfile. -> the Dockerfile's path."""
    ctx = Path(ctx)
    shutil.rmtree(ctx / "features", ignore_errors=True)
    (ctx / "features").mkdir(parents=True)
    for n, it in enumerate(items):
        shutil.copytree(it["folder"], ctx / "features" / str(n))
        (ctx / "features" / str(n) / "huginn-options.env").write_text("".join(f"{k}={shlex.quote(v)}\n" for k, v in it["env"].items()))
    (ctx / "Dockerfile").write_text(dockerfile(base, items, container_user, remote_user, final_user))
    return ctx / "Dockerfile"
