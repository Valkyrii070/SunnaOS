"""Code's build tasks: what a project can build, run, test and package, found from the files it has; and the
compiler's output turned into problems you can click.

A project is read for what it is (several kinds can live in one folder):
    Godot      project.godot              run the game, open the editor, import, export each preset
    Unreal     *.uproject                 build the editor and the game, code suggestions for clangd, open, play, package
    CMake      CMakeLists.txt             configure (Ninja when it's there), build, release build, test, clean
    Cargo      Cargo.toml                 build, release, run, test, check, clippy, clean
    Make       Makefile                   make, and each target it names
    Go         go.mod                     build, test, vet
    npm        package.json               each script
    .NET       *.sln / *.csproj           build, run, test
    its own    .huginn-tasks.json         [{"name": "...", "command": "...", "group": "build"}]

The first half of this file is plain functions (tested without a window); Builder at the end runs a task and keeps
its output.
"""
import configparser
import json
import os
import re
import shlex
import shutil
from pathlib import Path

from forge_core import APPS_DIR


CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "code-build.json"
GROUPS = ("build", "run", "test", "package", "clean", "setup")
OUTPUT_LIMIT = 5000           # lines kept of a task's output
PROBLEM_LIMIT = 500
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\r")

# What a game project needs that the system may not have yet. "apt" comes from Ubuntu's archive (the system asks for
# the password); "flatpak" from Flathub, into the user's own apps (no password).
TOOL_PACKS = {
    "Git LFS": {"apt": ["git-lfs"], "have": ["git-lfs"],
                "about": "Large files (textures, models, sound) kept out of Git's history. Most game projects need it."},
    "C++ build tools": {"apt": ["build-essential", "clang", "lld", "clangd", "cmake", "ninja-build", "gdb"], "have": ["clang", "cmake", "ninja", "clangd"],
                        "about": "Compilers, CMake and Ninja, the debugger, and clangd for suggestions and problems as you type."},
    "Godot 4": {"flatpak": ["org.godotengine.Godot"], "have": [],
                "about": "The Godot editor, from Flathub. Forge runs your game with it and takes GDScript suggestions from it while it's open."},
    "Godot 4 (.NET)": {"flatpak": ["org.godotengine.GodotSharp"], "apt": ["dotnet-sdk-10.0"], "have": [],
                       "about": "Godot with C# support, and the .NET SDK it builds with."},
    "Shader tools": {"apt": ["glslang-tools", "spirv-tools"], "have": ["glslangValidator"],
                     "about": "Checks GLSL shaders (glslangValidator) and works with SPIR-V."},
    "Unreal Engine prerequisites": {"apt": ["build-essential", "clangd", "git-lfs", "shared-mime-info", "xdg-user-dirs", "libvulkan1", "vulkan-tools"], "have": ["clangd", "git-lfs", "vulkaninfo"],
                                    "about": "What Unreal's own Setup.sh expects of the system, and clangd for its C++. The engine itself comes from Epic (a download or its GitHub source)."},
}
FLATPAK_DIRS = (Path.home() / ".local/share/flatpak/app", Path("/var/lib/flatpak/app"))


# ------------------------------------------------------------------------------------------------ finding the engines
def load_config() -> dict:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    except OSError:
        pass


def install_pack(pack: dict, installed=None) -> str:
    """Put in what a pack names: Ubuntu's packages (the system asks for the password) and Flathub's apps (into your
    own apps, no password). Returns "" when it is all there, else why not. Meant for a worker thread: it waits."""
    import subprocess
    why = ""
    missing = [p for p in pack.get("apt", []) if not (installed(p) if installed else False)]
    if missing:
        import huginn_packages                                       # fetches Ubuntu's package lists first when there are none
        why = huginn_packages.install(missing)
    for app in pack.get("flatpak", []) if not why else []:
        if flatpak_has(app):
            continue
        if not shutil.which("flatpak"):
            return "Flatpak isn't installed, so this can't be fetched from Flathub."
        try:
            subprocess.run(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", "https://dl.flathub.org/repo/flathub.flatpakrepo"], capture_output=True, timeout=120)
            done = subprocess.run(["flatpak", "install", "--user", "--noninteractive", "-y", "flathub", app], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
            if done.returncode != 0:
                tail = (done.stderr or done.stdout).strip().splitlines()
                why = f"{app} wasn't fetched from Flathub" + (f" ({tail[-1][:140]})" if tail else "") + "."
        except (OSError, subprocess.TimeoutExpired) as e:
            why = f"{app} wasn't fetched from Flathub ({e})."
    return why


def flatpak_has(app_id: str) -> bool:
    return any((d / app_id).is_dir() for d in FLATPAK_DIRS)


def pack_ready(name: str) -> bool:
    pack = TOOL_PACKS.get(name) or {}
    return all(shutil.which(p) for p in pack.get("have", [])) and all(flatpak_has(f) for f in pack.get("flatpak", []))


GODOT_TRUST_WHAT = ("Godot on this project: its editor plugins, @tool scripts and native extensions run "
                    "(for code help, importing its assets and running the game)")


def godot_trust_text(root) -> str:
    """What's shown, and kept as allowed, before Godot first runs on a project: one answer covers every way Forge
    starts it there (code help, importing, running, exporting), since each runs the project's own code."""
    return f"godot --editor --path {shlex.quote(str(root))}"


def godot_major(root: Path) -> int:
    """4 or 3: which Godot a project was made with (project.godot's config_version: 5 is Godot 4, 4 is Godot 3)."""
    try:
        m = re.search(r"^config_version\s*=\s*(\d+)", (root / "project.godot").read_text(encoding="utf-8", errors="replace"), re.M)
    except OSError:
        return 4
    return 3 if m and int(m.group(1)) <= 4 else 4


def godot_uses_dotnet(root: Path) -> bool:
    """A Godot project written in C#: it has a .csproj or .sln, or project.godot lists the C# feature."""
    try:
        text = (root / "project.godot").read_text(encoding="utf-8", errors="replace")
        return any(root.glob("*.csproj")) or any(root.glob("*.sln")) or "[dotnet]" in text or '"C#"' in text
    except OSError:
        return False


def godot_command(root: Path = None, cfg: dict = None) -> str:
    """The command that starts Godot for this project ("" when no Godot is installed): one you chose, one on the PATH,
    or Flathub's. A Godot 3 project gets Godot 3, a C# project the .NET editor."""
    cfg = load_config() if cfg is None else cfg
    chosen = str(cfg.get("godot") or os.environ.get("HUGINN_GODOT") or "")
    if chosen and (shutil.which(shlex.split(chosen)[0]) or Path(shlex.split(chosen)[0]).is_file()):
        return chosen
    major = godot_major(root) if root else 4
    dotnet = bool(root) and godot_uses_dotnet(root)
    try:                                                  # a version Godot Manager put in: the one this project was made with
        from forge_core import godot as huginn_godot
        minor = huginn_godot.read_project(root).get("minor") if root else None
        v = huginn_godot.pick_for(major, dotnet, minor)
        if v:
            return shlex.quote(v["bin"])
    except Exception:                                     # noqa: BLE001  (Godot Manager's files unreadable: carry on without)
        pass
    if major == 3:
        return next((n for n in ("godot3", "godot3-mono") if shutil.which(n)), "")
    names = (("godot-mono", "godot4-mono") if dotnet else ()) + ("godot4", "godot")
    for n in names:
        if shutil.which(n):
            return n
    for app in (("org.godotengine.GodotSharp",) if dotnet else ()) + ("org.godotengine.Godot", "org.godotengine.GodotSharp"):
        if flatpak_has(app):
            return f"flatpak run {app}"
    return ""


def uproject_of(root: Path):
    return next(iter(sorted(root.glob("*.uproject"))), None)


def unreal_valid(folder) -> bool:
    return bool(folder) and (Path(folder) / "Engine/Build/BatchFiles/Linux/Build.sh").is_file()


def unreal_root(uproject: Path = None, cfg: dict = None) -> str:
    """Where Unreal Engine is ("" when it isn't found): the folder you chose, UE_ROOT, the one this project names in
    Epic's own list (~/.config/Epic/UnrealEngine/Install.ini), or one of the usual places."""
    cfg = load_config() if cfg is None else cfg
    tried = [cfg.get("unreal"), os.environ.get("UE_ROOT"), os.environ.get("UNREAL_ENGINE_ROOT")]
    assoc = ""
    if uproject:
        try:
            assoc = str(json.loads(uproject.read_text(encoding="utf-8", errors="replace")).get("EngineAssociation") or "")
        except (OSError, ValueError):
            pass
        tried += [p for p in uproject.parents if unreal_valid(p)][:1]            # a project inside the engine's own tree
    ini = Path.home() / ".config/Epic/UnrealEngine/Install.ini"
    if ini.is_file():
        known = configparser.ConfigParser(strict=False, interpolation=None)
        known.optionxform = str
        try:
            known.read(ini, encoding="utf-8")
            rows = dict(known["Installations"]) if known.has_section("Installations") else {}
        except (configparser.Error, OSError):
            rows = {}
        tried += [rows.get(assoc), rows.get(assoc.strip("{}")), rows.get("{" + assoc.strip("{}") + "}")] + list(rows.values())
    home = Path.home()
    tried += [home / "UnrealEngine", home / "Unreal/UnrealEngine", Path("/opt/unreal-engine"), Path("/opt/UnrealEngine")]
    for base in (home, home / "Epic", home / "Unreal", Path("/opt")):
        try:
            tried += sorted((p for p in base.glob("UE_*") if p.is_dir()), reverse=True) + sorted((p for p in base.glob("Linux_Unreal_Engine_*") if p.is_dir()), reverse=True)
        except OSError:
            pass
    return next((str(Path(p)) for p in tried if unreal_valid(p)), "")


# ------------------------------------------------------------------------------------------------------------- tasks
def _task(tid: str, name: str, command: str, group: str = "build", detail: str = "", cwd: str = "") -> dict:
    return {"id": tid, "name": name, "command": command, "group": group, "detail": detail, "cwd": cwd}


def make_targets(root: Path, cap: int = 12) -> list:
    """The targets a Makefile names (the ones meant to be asked for: no patterns, no files with an ending)."""
    mk = next((root / n for n in ("GNUmakefile", "makefile", "Makefile") if (root / n).is_file()), None)
    if not mk:
        return []
    try:
        text = mk.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    phony = set(" ".join(re.findall(r"^\.PHONY\s*:\s*(.+)$", text, re.M)).split())
    found = []
    for m in re.finditer(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)", text, re.M):
        name = m.group(1)
        if name not in found and (name in phony or "." not in name):
            found.append(name)
    return found[:cap]


def export_presets(root: Path) -> list:
    """Godot's export presets: [(name, platform, path)]."""
    cfg = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        cfg.read(root / "export_presets.cfg", encoding="utf-8")
    except (configparser.Error, OSError):
        return []
    out = []
    for sec in cfg.sections():
        if re.fullmatch(r"preset\.\d+", sec):
            get = lambda k: cfg.get(sec, k, fallback="").strip().strip('"')          # noqa: E731
            if get("name"):
                out.append((get("name"), get("platform"), get("export_path")))
    return out


def tasks(root: Path, cfg: dict = None, known: dict = None) -> list:
    """Every task this project offers, the most useful first. The first "build" task is what Build (Ctrl+Shift+B) runs
    until you choose another."""
    if not root or not Path(root).is_dir():
        return []
    root, cfg, out = Path(root), (load_config() if cfg is None else cfg), []
    q = shlex.quote

    own = root / ".huginn-tasks.json"
    if own.is_file():
        try:
            rows = json.loads(own.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = []
        for i, row in enumerate(rows if isinstance(rows, list) else []):
            if isinstance(row, dict) and row.get("name") and row.get("command"):
                group = row.get("group") if row.get("group") in GROUPS else "build"
                out.append(_task(f"own:{i}", str(row["name"]), str(row["command"]), group, "from .huginn-tasks.json"))

    import huginn_vscode                                             # the project's .vscode/tasks.json, as VS Code would list them
    out += huginn_vscode.tasks(root, known)

    engine = False                                                  # (an engine here to make builds with: shipping is offered)
    if (root / "project.godot").is_file():
        godot = godot_command(root, cfg)
        engine = bool(godot)
        if godot:
            old = godot_major(root) == 3                               # (Godot 3 has other words for "no window" and "export")
            quiet = (shutil.which("godot3-server") or f"{godot} --no-window") if old else f"{godot} --headless"
            out += [_task("godot:run", "Run the Game", f"{godot} --path .", "run", "Godot"),
                    _task("godot:editor", "Open in Godot", f"{godot} --editor --path .", "run", "the editor; GDScript suggestions come from it while it's open")]
            if not old:
                out.append(_task("godot:import", "Import Assets", f"{godot} --headless --path . --import", "build", "what the editor does when it opens the project"))
            out.append(_task("godot:check", "Check Scripts", f"{quiet} --path . --quit", "build", "loads the project and its main scene, and reports script errors"))
            if godot_uses_dotnet(root) and shutil.which("dotnet"):
                out.append(_task("godot:dotnet", "Build C#", "dotnet build", "build", ".NET"))
            for name, platform, path in export_presets(root):
                dest = path or f"build/{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}"
                out.append(_task(f"godot:export:{name}", f"Export: {name}", f"mkdir -p {q(os.path.dirname(dest) or '.')} && {quiet} --path . {'--export' if old else '--export-release'} {q(name)} {q(dest)}",
                                 "package", platform))
        else:
            out.append(_task("setup:Godot 4", "Godot isn't installed: add it", "", "setup", "from Flathub"))

    uproj = uproject_of(root)
    if uproj:
        ue, name = unreal_root(uproj, cfg), uproj.stem
        engine = engine or bool(ue)
        try:
            has_code = bool(json.loads(uproj.read_text(encoding="utf-8", errors="replace")).get("Modules")) or (root / "Source").is_dir()
        except (OSError, ValueError):
            has_code = (root / "Source").is_dir()
        if ue:
            build, up = q(f"{ue}/Engine/Build/BatchFiles/Linux/Build.sh"), q(str(uproj))
            editor = q(f"{ue}/Engine/Binaries/Linux/UnrealEditor")
            if has_code:
                out += [_task("ue:editor", "Build Editor", f"{build} {name}Editor Linux Development -project={up} -waitmutex", "build", "Unreal, Development"),
                        _task("ue:game", "Build Game", f"{build} {name} Linux Development -project={up} -waitmutex", "build", "Unreal, Development"),
                        _task("ue:shipping", "Build Game (Shipping)", f"{build} {name} Linux Shipping -project={up} -waitmutex", "build", "Unreal, Shipping"),
                        _task("ue:clangd", "Refresh Code Suggestions", f"{build} -mode=GenerateClangDatabase -project={up} -game -engine {name}Editor Linux Development && cp {q(ue + '/compile_commands.json')} .",
                              "build", "writes compile_commands.json for clangd")]
            out += [_task("ue:open", "Open in Unreal Editor", f"{editor} {up}", "run", "Unreal"),
                    _task("ue:play", "Play", f"{editor} {up} -game -windowed -log", "run", "the game, without the editor")]
            if has_code:
                out += [_task("ue:files", "Generate Project Files", f"{q(ue + '/GenerateProjectFiles.sh')} -project={up} -game", "build", "after adding or removing source files"),
                        _task("ue:clean", "Clean", f"{build} {name}Editor Linux Development -project={up} -clean", "clean", "Unreal")]
            out.append(_task("ue:package", "Package for Linux", f"{q(ue + '/Engine/Build/BatchFiles/RunUAT.sh')} BuildCookRun -project={up} -platform=Linux -clientconfig=Development "
                                                               f"-build -cook -stage -pak -archive -archivedirectory={q(str(root / 'Packaged'))}", "package", "build, cook and stage into Packaged/"))
        else:
            out.append(_task("setup:unreal", "Unreal Engine isn't found: choose its folder", "", "setup", "the folder that holds Engine/ and Setup.sh"))

    if (root / "CMakeLists.txt").is_file():
        gen = " -G Ninja" if shutil.which("ninja") else ""
        conf = f"cmake -S . -B build{gen} -DCMAKE_BUILD_TYPE=Debug -DCMAKE_EXPORT_COMPILE_COMMANDS=ON"
        out += [_task("cmake:build", "Build", f"{conf} && cmake --build build --parallel", "build", "CMake, Debug, in build/"),
                _task("cmake:release", "Build (Release)", f"cmake -S . -B build-release{gen} -DCMAKE_BUILD_TYPE=Release && cmake --build build-release --parallel", "build", "CMake, in build-release/"),
                _task("cmake:configure", "Configure", conf, "build", "CMake; also writes compile_commands.json for clangd"),
                _task("cmake:test", "Run Tests", "ctest --test-dir build --output-on-failure", "test", "CTest"),
                _task("cmake:clean", "Clean", "cmake --build build --target clean", "clean", "CMake")]

    if (root / "Cargo.toml").is_file():
        out += [_task("cargo:build", "Build", "cargo build", "build", "Cargo"), _task("cargo:release", "Build (Release)", "cargo build --release", "build", "Cargo"),
                _task("cargo:run", "Run", "cargo run", "run", "Cargo"), _task("cargo:check", "Check", "cargo check", "build", "Cargo: errors without building"),
                _task("cargo:clippy", "Clippy", "cargo clippy", "build", "Cargo: lints"), _task("cargo:test", "Run Tests", "cargo test", "test", "Cargo"),
                _task("cargo:clean", "Clean", "cargo clean", "clean", "Cargo")]

    targets = make_targets(root)
    if targets or any((root / n).is_file() for n in ("GNUmakefile", "makefile", "Makefile")):
        jobs = f" -j{os.cpu_count() or 2}"
        out.append(_task("make", "Make", "make" + jobs, "build", "Makefile"))
        for t in targets:
            group = "clean" if "clean" in t else "test" if t in ("test", "check", "tests") else "run" if t == "run" else "package" if t in ("install", "dist", "package") else "build"
            if t != "all":
                out.append(_task(f"make:{t}", f"Make {t}", f"make{jobs if group == 'build' else ''} {q(t)}", group, "Makefile"))

    if (root / "go.mod").is_file():
        out += [_task("go:build", "Build", "go build ./...", "build", "Go"), _task("go:run", "Run", "go run .", "run", "Go"),
                _task("go:test", "Run Tests", "go test ./...", "test", "Go"), _task("go:vet", "Vet", "go vet ./...", "build", "Go")]

    if (root / "package.json").is_file():
        try:
            scripts = json.loads((root / "package.json").read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        for name in list(scripts if isinstance(scripts, dict) else {})[:16]:
            group = "build" if "build" in name or name in ("lint", "typecheck", "check") else "test" if "test" in name else "run"
            out.append(_task(f"npm:{name}", f"npm run {name}", f"npm run {q(name)}", group, str(scripts[name])[:80]))

    if not (root / "project.godot").is_file() and (any(root.glob("*.sln")) or any(root.glob("*.csproj"))) and shutil.which("dotnet"):
        out += [_task("dotnet:build", "Build", "dotnet build", "build", ".NET"), _task("dotnet:run", "Run", "dotnet run", "run", ".NET"), _task("dotnet:test", "Run Tests", "dotnet test", "test", ".NET")]

    # Windows builds, tested through Proton (huginn_protontest.py): Godot's Windows presets (exported first when they
    # haven't been), Unreal's staged and packaged builds, .exe files in the build folders
    import huginn_protontest
    tester = f"python3 {q(str(APPS_DIR / 'huginn_protontest.py'))}"
    first = ""
    for b in huginn_protontest.windows_builds(root)[:6]:
        rel = os.path.relpath(b["exe"], root) if b["exe"].startswith(str(root)) else b["exe"]
        if b["ready"]:
            out.append(_task(f"proton:{rel}", f"Test in Proton: {b['name']}", f"{tester} run {q(b['exe'])}", "run", f"{rel}, through Proton, as Linux and Steam Deck players run it"))
            first = first or b["exe"]
        elif b.get("preset"):
            export = next((t["command"] for t in out if t["id"] == f"godot:export:{b['preset']}"), "")
            if export:
                out.append(_task(f"proton:{rel}", f"Export and Test in Proton: {b['name']}", f"{export} && {tester} run {q(b['exe'])}", "run",
                                 f"exports {rel}, then runs it through Proton"))
    # the same builds, and the game from its engine, as a Steam Deck shows them (huginn_deck.py)
    deck = f"python3 {q(str(APPS_DIR / 'huginn_deck.py'))} run"
    for b in [b for b in huginn_protontest.windows_builds(root)[:6] if b["ready"]]:
        rel = os.path.relpath(b["exe"], root) if b["exe"].startswith(str(root)) else b["exe"]
        out.append(_task(f"deck:{rel}", f"Run as a Steam Deck: {b['name']}", f"{deck} {q(b['exe'])}", "run", f"{rel} through Proton, at 1280×800 and 60 a second"))
    godot_cmd = next((t["command"] for t in out if t["id"] == "godot:run"), "")
    if godot_cmd:
        out.append(_task("deck:godot", "Run the Game as a Steam Deck", f"{deck} --name {q(root.name)} -- {godot_cmd}", "run", "Godot, at the Deck's 1280×800 and 60 a second"))
    ue_play = next((t["command"] for t in out if t["id"] == "ue:play"), "")
    if ue_play:
        out.append(_task("deck:unreal", "Play as a Steam Deck", f"{deck} --name {q(root.name)} -- {ue_play.replace(' -windowed', '')} -ResX=1280 -ResY=800",
                         "run", "Unreal, at the Deck's 1280×800 and 60 a second"))
    # a Steam Deck on the network (huginn_remote_deck.py): the game sent to it and run on its screen
    if engine or first or godot_cmd or ue_play:
        out += deck_tasks(root, godot_cmd, [b for b in huginn_protontest.windows_builds(root)[:6] if b["ready"]])
    if first:
        out.append(_task("proton:every", "Test in Every Proton (1 min each)", f"{tester} every {q(first)} --seconds 60", "test",
                         f"{os.path.basename(first)}: starts in each Proton installed and passes if it's still running a minute later"))

    # shipping (huginn_ship.py): set up in the Ship sheet, then a task for each place the builds go
    import huginn_ship
    shipcfg = huginn_ship.load_project(root)
    has = {k: bool((shipcfg.get(k) or {}).get("project" if k == "itch" else "app")) for k in ("itch", "steam")}
    if has["itch"] or has["steam"] or engine or first:
        shipper = f"python3 {q(str(APPS_DIR / 'huginn_ship.py'))} push ."
        if has["itch"]:
            out.append(_task("ship:itch", "Ship to itch.io", f"{shipper} --to itch", "package", f"butler: {shipcfg['itch']['project']}"))
        if has["steam"]:
            out.append(_task("ship:steam", "Ship to Steam", f"{shipper} --to steam", "package", f"steamcmd: app {shipcfg['steam']['app']}"))
        if has["itch"] and has["steam"]:
            out.append(_task("ship:all", "Ship Everywhere", f"{shipper} --to all", "package", "itch.io and Steam"))
        if has["itch"] or has["steam"]:
            out.append(_task("ship:check", "Check What Would Ship", f"{shipper} --to all --check", "package", "looks the builds over and asks itch.io and Steam, uploading nothing"))
        out.append(_task("setup:ship", "Shipping…" if has["itch"] or has["steam"] else "Ship to Steam or itch.io…", "", "setup",
                         "where the builds go, the tools, signing in, the version and patch notes"))

    if uses_lfs(root) and not shutil.which("git-lfs"):
        out.append(_task("setup:Git LFS", "This project uses Git LFS: add it", "", "setup", "its large files are placeholders until then"))
    elif uses_lfs(root):
        out.append(_task("lfs:pull", "Fetch Large Files (Git LFS)", "git lfs install --local && git lfs pull", "setup", "Git LFS"))
    return out


def linux_builds(root: Path) -> list:
    """Linux builds the project has made: Godot's Linux exports that are there, and Unreal's packaged game.
    [{name, folder (relative), run (inside it)}]."""
    out = []
    if (root / "project.godot").is_file():
        for name, platform, path in export_presets(root):
            dest = root / path.removeprefix("res://") if path else None
            if platform.lower().startswith("linux") and dest and dest.is_file():
                out.append({"name": name, "folder": os.path.relpath(dest.parent, root), "run": dest.name})
    packaged = root / "Packaged" / "Linux"
    for sh in sorted(packaged.glob("*.sh"))[:2] if packaged.is_dir() else []:
        out.append({"name": f"{sh.stem} (packaged)", "folder": os.path.relpath(packaged, root), "run": sh.name})
    return out


def deck_tasks(root: Path, godot_cmd: str, windows: list) -> list:
    """Run on the paired Steam Deck: the Godot project itself (sent as it is, with the same Godot), Linux builds, and
    Windows builds through Proton there; and the sheet that pairs one."""
    import huginn_remote_deck as rdeck
    q, out, deck = shlex.quote, [], rdeck.find()
    if deck:
        remote = f"python3 {q(str(APPS_DIR / 'huginn_remote_deck.py'))} run --project ."
        who = deck["name"]
        if godot_cmd and not godot_uses_dotnet(root) and not godot_cmd.startswith("flatpak "):
            out.append(_task("deckrun:godot", f"Run on the Steam Deck ({who})", f"{remote} -- {godot_cmd}", "run",
                             "sends what changed and runs it on the Deck's screen; its stutters, errors and crashes come back here"))
        for b in linux_builds(root):
            out.append(_task(f"deckrun:{b['folder']}/{b['run']}", f"Run on the Steam Deck: {b['name']}", f"{remote} --folder {q(b['folder'])} -- {q(b['run'])}", "run",
                             f"{b['folder']}, on {who}"))
        for b in windows:
            exe = Path(b["exe"])
            rel = os.path.relpath(exe.parent, root) if str(exe).startswith(str(root)) else str(exe.parent)
            out.append(_task(f"deckrun:{rel}/{exe.name}", f"Run on the Steam Deck: {b['name']}", f"{remote} --folder {q(rel)} --proton -- {q(exe.name)}", "run",
                             f"{exe.name} through Proton on {who}"))
    out.append(_task("setup:studio", "Studio Setup…", "", "setup", "engine, Git, the project, a Steam Deck and a frame budget, as a checklist"))
    out.append(_task("setup:deck", "Steam Deck…" if deck else "Run on a Steam Deck: Pair One…", "", "setup",
                     "Decks on your network that games are sent to" if deck else "a Steam Deck on your network, to send the game to"))
    return out


def uses_lfs(root: Path) -> bool:
    try:
        return "filter=lfs" in (root / ".gitattributes").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def default_task(found: list, chosen: str = "") -> dict:
    """What Build runs: the task you chose for this project, else the first build task."""
    return next((t for t in found if t["id"] == chosen and t["command"]), None) or next((t for t in found if t.get("default") and t["command"]), None) \
        or next((t for t in found if t["group"] == "build" and t["command"]), None) \
        or next((t for t in found if t["command"]), None)


# ------------------------------------------------------------------------------------------- reading compiler output
SEVERITY = {"fatal error": 1, "error": 1, "warning": 2, "note": 3, "info": 3, "help": 3}
_GNU = re.compile(r"^\s*(?P<file>(?:[A-Za-z]:)?[^\s:()][^:()\n]*?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?:(?P<sev>fatal error|error|warning|note|info)\b[^:]*:)?\s*(?P<msg>.*)$")
_MS = re.compile(r"^\s*(?P<file>(?:[A-Za-z]:)?[^\s()][^()\n]*?)\((?P<line>\d+)(?:,(?P<col>\d+))?(?:,\d+,\d+)?\)\s*:\s*(?P<sev>fatal error|error|warning|note|info)\s*(?P<code>[A-Za-z]+\d+)?\s*:?\s*(?P<msg>.*)$")
_RUST_HEAD = re.compile(r"^(?P<sev>error|warning)(?:\[(?P<code>[A-Z]\d+)\])?:\s*(?P<msg>.+)$")
_RUST_AT = re.compile(r"^\s*-->\s*(?P<file>.+?):(?P<line>\d+):(?P<col>\d+)\s*$")
_CMAKE = re.compile(r"^CMake (?P<sev>Error|Warning)(?: \(dev\))? at (?P<file>.+?):(?P<line>\d+)\s*(?:\((?P<what>[^)]*)\))?:?\s*$")
_GODOT_HEAD = re.compile(r"^\s*(?:SCRIPT ERROR|ERROR|USER ERROR|USER SCRIPT ERROR|WARNING|USER WARNING):\s*(?P<msg>.+)$")
_GODOT_AT = re.compile(r"^\s*[Aa]t:\s*(?:.*?\()?(?P<file>res://[^:()]+):(?P<line>\d+)\)?")
_GODOT_LINE = re.compile(r"^\s*(?P<file>res://[^:\s]+):(?P<line>\d+)\s*-\s*(?P<msg>.+)$")
_PY = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)')
_MAKE_DIR = re.compile(r"^make(?:\[\d+\])?: (Entering|Leaving) directory [`'](.+)'$")


def locate(name: str, root: Path, dirs: list = (), there=None) -> str:
    """The real path of a file a compiler named ("" when there is no such file): absolute, relative to the project,
    to a directory make said it entered, or to one of the usual build folders. res:// is Godot's name for the project."""
    name = name.strip().strip('"')
    if name.startswith("res://"):
        name = name[6:]
    if there and name.startswith("/"):                               # a path on the other computer: the same file under the mount
        name = there[0].to_local(there[1], there[2], name) or name
    if not name or len(name) > 1024 or "\0" in name:
        return ""
    p = Path(name)
    entered = [Path(there[0].to_local(there[1], there[2], d) or d) if there else Path(d) for d in reversed(list(dirs))]      # (make's directories are the other computer's)
    tries = [p] if p.is_absolute() else [d / p for d in entered] + [root / p] + [root / b / p for b in ("build", "build-release", "Source", "src")]
    for t in tries:
        try:
            if t.is_file():
                return os.path.normpath(str(t))
        except OSError:
            pass
    return ""


def parse_line(line: str, root: Path, state: dict):
    """One line of a task's output. Returns a problem {path, line, col, severity, message} (line and col count from 0)
    when the line names a place in a real file, else None. `state` carries what earlier lines said (a Rust or Godot
    message comes a line before its place; make says which directory it is in)."""
    text = ANSI.sub("", line).rstrip()
    dirs = state.setdefault("dirs", [])
    m = _MAKE_DIR.match(text)
    if m:
        if m.group(1) == "Entering":
            dirs.append(m.group(2))
        elif dirs:
            dirs.pop()
        return None

    def problem(file, ln, col, sev, msg):
        path = locate(file, root, dirs, state.get("there"))
        if not path:
            return None
        return {"path": path, "line": max(0, int(ln) - 1), "col": max(0, int(col or 1) - 1), "severity": sev, "message": (msg or "").strip()[:600] or "here"}

    m = _RUST_AT.match(text)
    if m and state.get("head"):
        sev, msg = state.pop("head")
        return problem(m.group("file"), m.group("line"), m.group("col"), sev, msg)
    m = _GODOT_AT.match(text)
    if m and state.get("godot"):
        sev, msg = state.pop("godot")
        return problem(m.group("file"), m.group("line"), 1, sev, msg)
    if state.get("cmake") and text.strip():
        file, ln, sev, what = state.pop("cmake")
        return problem(file, ln, 1, sev, text.strip() + (f" ({what})" if what else ""))

    m = _RUST_HEAD.match(text)
    if m and not text.startswith(("error: could not compile", "error: aborting", "warning: unused manifest")):
        state["head"] = (SEVERITY[m.group("sev")], m.group("msg") + (f" [{m.group('code')}]" if m.group("code") else ""))
        return None
    m = _CMAKE.match(text)
    if m:
        state["cmake"] = (m.group("file"), m.group("line"), 1 if m.group("sev") == "Error" else 2, m.group("what") or "")
        return None
    m = _GODOT_LINE.match(text)
    if m:
        return problem(m.group("file"), m.group("line"), 1, 2 if "warning" in m.group("msg").lower()[:12] else 1, m.group("msg"))
    m = _GODOT_HEAD.match(text)
    if m:
        state["godot"] = (2 if "WARNING" in text.split(":")[0] else 1, m.group("msg"))
        return None
    m = _MS.match(text)
    if m:
        return problem(m.group("file"), m.group("line"), m.group("col"), SEVERITY.get(m.group("sev"), 1), m.group("msg") + (f" [{m.group('code')}]" if m.group("code") else ""))
    m = _GNU.match(text)
    if m and (m.group("sev") or m.group("msg")):
        return problem(m.group("file"), m.group("line"), m.group("col"), SEVERITY.get(m.group("sev") or "", 1), m.group("msg"))
    m = _PY.match(text)
    if m:
        return problem(m.group("file"), m.group("line"), 1, 1, "in the traceback")
    return None


def kind_of(text: str, found) -> str:
    """How a line of output is shown: error, warning, note or plain."""
    if found:
        return {1: "error", 2: "warning"}.get(found["severity"], "note")
    low = ANSI.sub("", text).lstrip().lower()
    if low.startswith(("error", "fatal error", "script error", "user error", "cmake error", "ld: error", "collect2: error", "ninja: build stopped", "failed")) or " error: " in low[:160]:
        return "error"
    if low.startswith(("warning", "user warning", "cmake warning")) or " warning: " in low[:160]:
        return "warning"
    return "plain"


def summary(code: int, crashed: bool, problems: list, seconds: float, stopped: bool = False) -> str:
    errors = sum(1 for p in problems if p["severity"] == 1)
    warnings = sum(1 for p in problems if p["severity"] == 2)
    took = f"{seconds:.1f} s" if seconds < 60 else f"{int(seconds // 60)} min {int(seconds % 60)} s"
    counts = ", ".join(f"{n} {word}{'' if n == 1 else 's'}" for n, word in ((errors, "error"), (warnings, "warning")) if n)
    if stopped:
        return f"Stopped after {took}"
    if crashed:
        return f"Couldn't be run ({took})"
    if code == 0:
        return f"Done in {took}" + (f" · {counts}" if counts else "")
    return f"Failed after {took}" + (f" · {counts}" if counts else f" · exit code {code}")
