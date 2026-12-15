"""Huginn Code's debugger, over the Debug Adapter Protocol (the protocol VS Code's debuggers speak).

    Python                  debugpy (python3 -m debugpy.adapter)
    C, C++, Rust, Go, …     GDB 14 and later (gdb -i dap), or LLDB (lldb-dap) when it's the one installed or the
                            project's launch.json asks for it, on the program you build; Code asks which program,
                            and remembers it in the project's .huginn-debug file
    C#                      netcoredbg (Samsung's open-source .NET debugger; Forge fetches it when asked): a Godot
                            .NET game run by its Godot, or a .NET program's .dll

Code sets breakpoints (with a condition, a hit count, or a message to log instead of stopping; on a function by
name; on exceptions), starts the program, and when it stops shows where (the call stack, each thread's), what
everything holds (variables, opened a level at a time, and changed in place), the watched expressions, the values
beside the code, and lets you step over, into and out, run to a line, carry on, or type an expression to work out in
the stopped program. What the program prints shows in the Debug console.
"""
import io
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from forge_core.dap import GODOT_ATTACH_HELP, GODOT_LAUNCH_GRACE_MS, OBJECT, ptrace_note, s_is_big, shown
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from forge_qml.dap_qt import DapClient, Debugger


def __getattr__(name):
    # Adapter discovery also runs without a window. Load Qt only for legacy Qt callers.
    if name in ("DapClient", "Debugger"):
        from forge_qml import dap_qt
        return getattr(dap_qt, name)
    raise AttributeError(name)


# Keep the existing debugger API available to Forge while its implementation lives in two packages.
__all__ = [
    "DapClient", "Debugger", "GODOT_ATTACH_HELP", "GODOT_LAUNCH_GRACE_MS", "OBJECT", "ptrace_note", "s_is_big", "shown",
    "COMPILED", "has_debugpy", "gdb_has_dap", "lldb_dap", "native_for", "adapter_for",
    "netcoredbg", "NETCOREDBG_VERSION", "NETCOREDBG_URL", "netcoredbg_url", "get_netcoredbg", "guess_dll", "csharp_for",
    "GODOT_DAP_PORT", "port_open", "godot_scene", "godot_for", "unreal_printers", "unreal_for", "godot_game",
    "godot_server_setting", "processes", "attach_for", "saved_program", "guess_program",
]

COMPILED = {"C", "C++", "Rust", "Go", "Zig", "Fortran", "D", "Pascal"}


def has_debugpy(python: str = "python3") -> bool:
    try:
        return subprocess.run([python, "-c", "import debugpy"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def gdb_has_dap() -> bool:
    if not shutil.which("gdb"):
        return False
    try:
        out = subprocess.run(["gdb", "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10).stdout
        major = int(out.split("\n")[0].rsplit(" ", 1)[-1].split(".")[0])
        return major >= 14
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return False


def lldb_dap() -> str:
    """LLDB's debug adapter (lldb-dap; lldb-vscode before LLVM 18), "" when there is none."""
    names = ["lldb-dap"] + [f"lldb-dap-{v}" for v in range(30, 17, -1)] + ["lldb-vscode"] + [f"lldb-vscode-{v}" for v in range(17, 10, -1)]
    for n in names:
        found = shutil.which(n)
        if found:
            return found
    for p in sorted(Path("/usr/lib").glob("llvm-*/bin/lldb-dap"), reverse=True):
        if os.access(p, os.X_OK):
            return str(p)
    return ""


def native_for(program: str, root: Path, prefer: str = "", args: list = (), env: dict = None, stop_at_entry: bool = False) -> tuple:
    """(adapter command, launch arguments, name) for a compiled program: GDB, or LLDB when asked for (`prefer`
    "lldb") or when it's the only one installed."""
    gdb, lldb = gdb_has_dap(), lldb_dap()
    if lldb and (prefer == "lldb" or not gdb):
        launch = {"program": program, "args": list(args), "cwd": str(root), "stopOnEntry": bool(stop_at_entry)}
        if env:
            launch["env"] = [f"{k}={v}" for k, v in env.items()]
        return ([lldb], launch, "LLDB")
    if not gdb:
        raise ValueError("Debugging compiled programs needs GDB 14 or later (the gdb package), or LLDB (the lldb package).")
    launch = {"program": program, "args": list(args), "cwd": str(root), "stopAtBeginningOfMainSubprogram": bool(stop_at_entry)}
    if env:
        launch["env"] = dict(env)
    return (["gdb", "-q", "-i", "dap"], launch, "GDB")


def adapter_for(lang: str, file: str, root: Path, program: str = "", python: str = "python3", prefer: str = "") -> tuple:
    """(adapter command, launch arguments, name) for a file, or a ValueError saying what's missing (LookupError
    "program": which program to debug has to be asked; "netcoredbg": the C# debugger has to be fetched)."""
    if lang == "Python":
        if not has_debugpy(python):
            raise ValueError("Debugging Python needs debugpy (the python3-debugpy package).")
        return ([python, "-m", "debugpy.adapter"],
                {"type": "python", "request": "launch", "name": "Sunna Forge", "program": file, "cwd": str(root), "console": "internalConsole",
                 "justMyCode": True, "redirectOutput": True, "showReturnValue": True}, "debugpy")
    if lang in COMPILED:
        if not gdb_has_dap() and not lldb_dap():
            raise ValueError("Debugging compiled programs needs GDB 14 or later (the gdb package), or LLDB (the lldb package).")
        if not program:
            raise LookupError("program")
        return native_for(program, root, prefer)
    if lang == "C#":
        return csharp_for(Path(root), program)
    raise ValueError(f"Forge can't debug {lang or 'this kind of file'} yet. Run it instead (Ctrl+F5).")


# ---------------------------------------------------------------- C#: netcoredbg
def _tools() -> Path:
    try:
        import huginn_ship
        return Path(huginn_ship.TOOLS)
    except Exception:                                     # noqa: BLE001  (the tools folder as huginn_ship has it)
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "tools"


def netcoredbg() -> str:
    """The C# debugger: the system's, or the one Forge fetched ("" when neither)."""
    from huginn_store import replace_directory

    found = shutil.which("netcoredbg")
    if found:
        return found
    mine = _tools() / "netcoredbg" / "netcoredbg"
    try:
        replace_directory(mine.parent)
    except OSError:
        pass
    return str(mine) if mine.is_file() and os.access(mine, os.X_OK) else ""


NETCOREDBG_VERSION = "3.2.0-1092"
NETCOREDBG_URL = f"https://github.com/Samsung/netcoredbg/releases/download/{NETCOREDBG_VERSION}/netcoredbg-linux-{{arch}}.tar.gz"
# Linux asset digests from https://api.github.com/repos/Samsung/netcoredbg/releases/tags/3.2.0-1092
NETCOREDBG_SHA256 = {
    "amd64": "080eb3b2d2152465f599d3b33d1ee6e747794e11cc0a3773ec689f5e5f2c5afa",
    "arm64": "065ff49badec8a695dbea2de6ab6a330c774a191e426a217ab8cc05250627ccb",
}


def _netcoredbg_arch() -> str:
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    if not arch:
        raise OSError(f"netcoredbg isn't made for this computer's processor ({platform.machine()}).")
    return arch


def netcoredbg_url() -> str:
    return NETCOREDBG_URL.format(arch=_netcoredbg_arch())


def get_netcoredbg(url: str = "", dest: Path = None, fetch=None, *, sha256: str = None) -> str:
    """Install Samsung's verified debugger archive and return its pinned version."""
    import huginn_ship
    from huginn_store import _set_mode, replace_directory

    dest = Path(dest or _tools() / "netcoredbg")
    replace_directory(dest, wait=5)
    expected = NETCOREDBG_SHA256[_netcoredbg_arch()] if sha256 is None else sha256
    data = huginn_ship._verified_download(url or netcoredbg_url(), expected, "NetCoreDbg", fetch)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{dest.name}.unpacking-", dir=dest.parent) as part:
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
                members = t.getmembers()
                names = [m.name[2:] if m.name.startswith("./") else m.name for m in members]
                if "netcoredbg/netcoredbg" not in names or any(n.startswith("/") or ".." in Path(n).parts for n in names):
                    raise OSError("what came isn't netcoredbg")
                t.extractall(part, filter="data")
        except (tarfile.TarError, EOFError, OSError) as err:
            raise OSError(str(err) if isinstance(err, OSError) and "isn't netcoredbg" in str(err) else f"what came isn't netcoredbg ({err})") from None
        stage = Path(part) / "netcoredbg"
        binary = stage / "netcoredbg"
        if not binary.is_file():
            raise OSError("what came isn't netcoredbg")
        with binary.open("rb") as file:
            _set_mode(file.fileno(), 0o755)
        replace_directory(dest, stage, wait=5)
    return f"NET Core debugger {NETCOREDBG_VERSION}"


def guess_dll(root: Path) -> str:
    """A .NET project's built program: the newest <project>.dll under bin/Debug (then bin/Release)."""
    best = None
    for proj in sorted(Path(root).rglob("*.csproj"))[:20]:
        if any(part in (".godot", "bin", "obj", "node_modules") for part in proj.relative_to(root).parts[:-1]):
            continue
        for kind in ("Debug", "Release"):
            for dll in (proj.parent / "bin" / kind).glob(f"*/{proj.stem}.dll"):
                try:
                    if best is None or dll.stat().st_mtime > best.stat().st_mtime:
                        best = dll
                except OSError:
                    continue
            if best is not None:
                break
    return str(best) if best else ""


def csharp_for(root: Path, program: str = "", godot: str = "") -> tuple:
    """(adapter command, launch arguments, name) for C#: a Godot .NET game, run by its Godot (the .NET editor build;
    netcoredbg follows the game's own .NET as it starts), or a .NET program's .dll. LookupError "netcoredbg" when
    the debugger has to be fetched first; ValueError when something else is missing."""
    dbg = netcoredbg()
    if not dbg:
        raise LookupError("netcoredbg")
    root = Path(root)
    if (root / "project.godot").is_file():
        if not godot:
            from forge_core import build as hb
            godot = hb.godot_command(root)
        import shlex
        parts = shlex.split(godot) if godot else []
        if not parts:
            raise ValueError("Debugging a Godot C# game needs Godot .NET: add it in Godot Manager.")
        if parts[0] == "flatpak":
            raise ValueError("Godot from Flathub can't be debugged from outside its sandbox: add Godot .NET in Godot Manager.")
        return ([dbg, "--interpreter=vscode"], {"type": "coreclr", "request": "launch", "program": parts[0], "args": parts[1:] + ["--path", str(root)],
                                                 "cwd": str(root), "stopAtEntry": False}, "netcoredbg")
    dll = program if program.endswith(".dll") else guess_dll(root)
    if not dll:
        raise ValueError("Build the project first (Ctrl+Shift+B): Forge debugs the .dll the build makes.")
    return ([dbg, "--interpreter=vscode"], {"type": "coreclr", "request": "launch", "program": dll, "args": [], "cwd": str(root), "stopAtEntry": False}, "netcoredbg")


# ---------------------------------------------------------------- games: Godot through its editor, Unreal under GDB
GODOT_DAP_PORT = 6006           # Godot 4's editor: Editor Settings › Network › Debug Adapter › Remote Port


def port_open(host: str, port: int, wait: float = 0.3) -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=wait):
            return True
    except OSError:
        return False


def godot_scene(root: Path, scene: str) -> str:
    """What Godot's editor is asked to play: "main", "current" (the scene open in the editor), or a scene file of the
    project, as a res:// path."""
    if scene in ("main", "current") or scene.startswith("res://"):
        return scene
    try:
        rel = Path(scene).resolve().relative_to(root.resolve())
    except ValueError:
        raise ValueError("That scene isn't in this project.") from None
    if rel.suffix not in (".tscn", ".scn"):
        raise ValueError("Only a scene (.tscn) can be played.")
    return "res://" + rel.as_posix()


def godot_for(root: Path, scene: str = "main", port: int = GODOT_DAP_PORT, python: str = "python3", reachable=port_open) -> tuple:
    """(adapter command, launch arguments, name) to debug a Godot 4 game. Godot's editor is the debug adapter itself:
    while the project is open in it, it answers on 127.0.0.1:6006, starts the game when asked and stops it at Code's
    breakpoints in GDScript (huginn_lsp_tcp.py carries the conversation; this computer only)."""
    from forge_core import build as hb
    root = Path(root)
    if not (root / "project.godot").is_file():
        raise ValueError("This isn't a Godot project (it has no project.godot).")
    if hb.godot_major(root) == 3:
        raise ValueError("Godot 3's editor can't be debugged from outside it; Godot 4's can.")
    if not reachable("127.0.0.1", port):
        raise ValueError("Open the project in Godot's editor first (Build › Open in the editor): the game is debugged through it. "
                         f"(It listens on port {port}: Editor Settings › Network › Debug Adapter.)")
    args = {"type": "godot", "request": "launch", "name": "Sunna Forge", "project": str(root), "scene": godot_scene(root, scene),
            "platform": "host", "noDebug": False}
    return ([python, str(Path(__file__).resolve().with_name("huginn_lsp_tcp.py")), "127.0.0.1", str(int(port))], args, "Godot")


def unreal_printers(engine: str) -> list:
    """GDB's commands that load Epic's pretty printers (FString, TArray, TMap… shown as their contents), when the engine
    has them (Engine/Extras/GDBPrinters)."""
    folder = Path(engine) / "Engine/Extras/GDBPrinters"
    try:
        found = sorted(p for p in folder.glob("*.py") if p.is_file())
    except OSError:
        found = []
    return [f"source {found[0]}"] if found else []


def unreal_for(uproject: Path, engine: str, game: bool = False) -> tuple:
    """(adapter command, launch arguments, name, commands for GDB after it starts) to debug an Unreal project's C++:
    the editor with the project open (game False), or the game on its own (-game). The project's code must have been
    built (Build › Build the editor) for its breakpoints to be found."""
    exe = Path(engine) / "Engine/Binaries/Linux/UnrealEditor"
    if not exe.is_file():
        raise ValueError("Unreal Editor isn't built in that engine folder yet (Engine/Binaries/Linux/UnrealEditor).")
    if not gdb_has_dap():
        raise ValueError("Debugging Unreal needs GDB 14 or later (the gdb package).")
    args = {"program": str(exe), "args": [str(uproject)] + (["-game", "-log", "-windowed"] if game else []), "cwd": str(Path(uproject).parent),
            "stopAtBeginningOfMainSubprogram": False}
    # the engine signals itself in the course of things; those aren't stops
    after = ["handle SIGUSR1 nostop noprint pass", "handle SIGUSR2 nostop noprint pass"] + unreal_printers(engine)
    return (["gdb", "-q", "-i", "dap"], args, "GDB", after)


# ---------------------------------------------------------------- attaching to a program that is already running
def godot_game(exe: str, args: list) -> bool:
    """The editor's child carries --editor-pid, distinct from --editor."""
    if not re.match(r"godot(?:[34]|[._-]|$)", exe, re.I):
        return False
    return not any(flag in args for flag in ("--editor", "-e", "--project-manager", "-p", "--import", "--lsp-port"))


def godot_server_setting(root: Path) -> str:
    # Read only the saved preference. The open editor may still need a restart.
    try:
        with (root / ".godot/editor/project_metadata.cfg").open(encoding="utf-8", errors="replace") as stream:
            debug = False
            for line in stream.read(256 * 1024).splitlines():
                line = line.strip()
                if line.startswith("["):
                    debug = line == "[debug_options]"
                elif debug and re.fullmatch(r"server_keep_open\s*=\s*true", line):
                    return "on"
    except FileNotFoundError:
        return "off"
    except OSError:
        return "unknown"
    return "off"


def processes(limit: int = 400) -> list:
    """The user's own running programs, newest first: [{pid, name, command, kind}] where kind is "python" (debugpy can
    attach), "godot" (through the editor) or "native" (GDB). Code itself and kernel threads are left out."""
    me, uid, out = os.getpid(), os.getuid(), []
    try:
        pids = sorted((int(n) for n in os.listdir("/proc") if n.isdigit()), reverse=True)
    except OSError:
        return out
    for pid in pids:
        if pid == me or pid == os.getppid():
            continue
        base = f"/proc/{pid}"
        try:
            if os.stat(base).st_uid != uid:
                continue
            raw = Path(base, "cmdline").read_bytes()
            if not raw:
                continue                                           # a kernel thread, or one that has gone
            args = [a.decode("utf-8", "replace") for a in raw.rstrip(b"\0").split(b"\0")]
            name = Path(base, "comm").read_text(encoding="utf-8", errors="replace").strip()
            try:
                exe = os.path.basename(os.readlink(base + "/exe"))
            except OSError:
                exe = os.path.basename(args[0])
        except (OSError, ValueError):
            continue
        if "debugpy" in " ".join(args[:6]) or (exe == "gdb" and "dap" in args) or "huginn_app.py" in " ".join(args[:3]):
            continue
        kind = "python" if re.match(r"python(\d+(\.\d+)?)?$", exe) else "native"
        if godot_game(exe, args):
            kind = "godot"
        out.append({"pid": pid, "name": name, "command": " ".join(" ".join(args).split())[:300], "kind": kind})
        if len(out) >= limit:
            break
    return out


def attach_for(kind: str, pid: int = 0, host: str = "", port: int = 0, program: str = "", mappings: list = (), python: str = "python3") -> tuple:
    """(adapter command, attach arguments, name) for a running program: by process number, or one waiting on a port
    (debugpy's --listen; gdbserver). `mappings` are [(folder here, the same folder where the program runs)]."""
    if kind == "python":
        if not has_debugpy(python):
            raise ValueError("Debugging Python needs debugpy (the python3-debugpy package).")
        args = {"type": "python", "request": "attach", "name": "Sunna Forge", "justMyCode": False, "redirectOutput": True}
        if port:
            # A program started with "python3 -m debugpy --listen PORT" has its own adapter waiting on that port:
            # Code talks to it there (huginn_lsp_tcp.py carries the conversation; this computer only).
            if (host or "127.0.0.1") not in ("127.0.0.1", "localhost", "::1"):
                raise ValueError(f"Forge attaches to debugpy on this computer only. For {host}, open that computer over SSH (Remote), or forward its port here with ssh -L.")
            args["connect"] = {"host": "127.0.0.1", "port": int(port)}
            if mappings:
                args["pathMappings"] = [{"localRoot": str(here), "remoteRoot": str(there)} for here, there in mappings]
            return ([python, str(Path(__file__).resolve().with_name("huginn_lsp_tcp.py")), "127.0.0.1", str(int(port))], args, "debugpy")
        elif pid > 1:
            args["processId"] = int(pid)
        else:
            raise ValueError("Which program? It needs a process number, or the port debugpy is listening on.")
        if mappings:
            args["pathMappings"] = [{"localRoot": str(here), "remoteRoot": str(there)} for here, there in mappings]
        return ([python, "-m", "debugpy.adapter"], args, "debugpy")
    if not gdb_has_dap():
        raise ValueError("Debugging compiled programs needs GDB 14 or later (the gdb package).")
    args = {}
    if port:
        args["target"] = f"{host or '127.0.0.1'}:{int(port)}"
    elif pid > 1:
        args["pid"] = int(pid)
    else:
        raise ValueError("Which program? It needs a process number, or the address gdbserver is listening on.")
    if program:
        args["program"] = program
    return (["gdb", "-q", "-i", "dap"], args, "GDB")


def saved_program(root: Path) -> str:
    try:
        return (root / ".huginn-debug").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def guess_program(root: Path) -> str:
    """For compiled projects: the newest executable in the usual build folders."""
    best = None
    for folder in ("build", "target/debug", "bin", "out", "cmake-build-debug", "."):
        base = root / folder
        if not base.is_dir():
            continue
        for p in base.iterdir() if folder == "." else base.rglob("*"):
            try:
                if p.is_file() and os.access(p, os.X_OK) and p.suffix in ("", ".out") and not p.name.startswith(".") and p.stat().st_size > 1000:
                    with open(p, "rb") as f:
                        if f.read(4) != b"\x7fELF":
                            continue
                    if best is None or p.stat().st_mtime > best.stat().st_mtime:
                        best = p
            except OSError:
                continue
    return str(best) if best else ""
