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
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, QTimer, Signal, Slot

COMPILED = {"C", "C++", "Rust", "Go", "Zig", "Fortran", "D", "Pascal"}
OBJECT = re.compile(r"<(?:[\w.]+\.)?(\w+) (?:object|instance) at 0x[0-9a-fA-F]+>")


def shown(value: str) -> str:
    """A value as the lists show it: Python's <game.Enemy object at 0x7f…> as Enemy (its contents open below)."""
    if re.fullmatch(r"<EncodedObjectAsID#-?\d+>", value or ""):
        return "Object"
    m = OBJECT.fullmatch(value or "")
    return m.group(1) if m else value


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
GODOT_LAUNCH_GRACE_MS = 3000    # Allow a delayed process announcement after an ambiguous exit.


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
GODOT_ATTACH_HELP = ("Start the game from Godot’s editor. For a game started by hand, turn on Debug › Keep Debug Server Open, "
                     "restart the editor, then start the game with --remote-debug tcp://127.0.0.1:6007.")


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


def ptrace_note() -> str:
    """Why attaching to a running program may be refused on this system ("" when nothing stands in the way)."""
    try:
        scope = int(Path("/proc/sys/kernel/yama/ptrace_scope").read_text().strip())
    except (OSError, ValueError):
        return ""
    if scope >= 2:
        return "This system lets only an administrator attach to running programs (kernel.yama.ptrace_scope is 2 or more)."
    if scope == 1:
        return ("This system only lets a program be attached to by the one that started it (kernel.yama.ptrace_scope is 1, Ubuntu's default). "
                "To allow it until the next restart, run in a terminal:  sudo sysctl kernel.yama.ptrace_scope=0")
    return ""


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


class DapClient(QObject):
    """One debug adapter, spoken to over its standard input and output, messages framed as in LSP."""
    event = Signal(str, "QVariantMap")
    gone = Signal()

    def __init__(self, argv: list, cwd: str, parent=None):
        super().__init__(parent)
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(cwd)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda *_: self._went())
        self.proc.errorOccurred.connect(lambda e: self._went() if e == QProcess.ProcessError.FailedToStart else None)
        self._buf, self._seq, self._waiting = b"", 1, {}
        self.proc.start(argv[0], argv[1:])

    def request(self, command: str, args: dict = None, then=None) -> int:
        seq = self._seq
        self._seq += 1
        msg = {"seq": seq, "type": "request", "command": command}
        if args is not None:
            msg["arguments"] = args
        if then:
            self._waiting[seq] = then
        body = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        return seq

    def _read(self) -> None:
        self._buf += bytes(self.proc.readAllStandardOutput())
        while True:
            head, sep, rest = self._buf.partition(b"\r\n\r\n")
            if not sep:
                return
            length = next((int(l.split(b":", 1)[1]) for l in head.split(b"\r\n") if l.lower().startswith(b"content-length")), None)
            if length is None or len(rest) < length:
                return
            body, self._buf = rest[:length], rest[length:]
            try:
                msg = json.loads(body)
            except ValueError:
                continue
            if msg.get("type") == "response":
                then = self._waiting.pop(msg.get("request_seq"), None)
                if then:
                    then(msg.get("body") or {}, None if msg.get("success") else (msg.get("message") or "failed"))
            elif msg.get("type") == "event":
                self.event.emit(msg.get("event", ""), msg.get("body") or {})
            elif msg.get("type") == "request" and msg.get("command") == "runInTerminal":
                self._reply(msg, {})                                  # we always ask for the internal console

    def _reply(self, req: dict, body: dict) -> None:
        msg = {"seq": self._seq, "type": "response", "request_seq": req.get("seq"), "success": True, "command": req.get("command"), "body": body}
        self._seq += 1
        data = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)

    def _went(self) -> None:
        try:
            self.gone.emit()
        except RuntimeError:                                          # (stopped and let go of already)
            pass

    def disconnect_godot(self, terminate: bool) -> bool:
        # Flushing the pipe only reaches our bridge. Killing it before the editor
        # replies can strand the game. Drain replies without re-entering the UI.
        self.event.disconnect()
        self._waiting.clear()
        replies = []
        self.request("disconnect", {"terminateDebuggee": terminate}, lambda body, error: replies.append(error))
        deadline = time.monotonic() + 1
        while not replies:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0 or not self.proc.waitForReadyRead(remaining):
                break
        return replies == [None]

    def stop(self) -> None:
        for sig in (self.proc.finished, self.proc.errorOccurred, self.proc.readyReadStandardOutput):
            try:
                sig.disconnect()
            except (RuntimeError, TypeError):
                pass
        if self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1500)


class Debugger(QObject):
    """A debugging session as Code's window sees it."""
    changed = Signal()
    printed = Signal()
    said = Signal(str, bool)
    landed = Signal(str, int)                 # file, line (0-based): show it in the editor
    hovered = Signal(str, str)                # an expression under the pointer, what it holds

    def __init__(self, parent=None):
        super().__init__(parent)
        self._client = None
        self._awaiting_game = self._early_exit = False
        self._launch_timer = QTimer(self, singleShot=True)
        self._launch_timer.timeout.connect(self._game_missing)
        self._state, self._adapter, self._reason = "idle", "", ""
        self._there, self._here = (lambda p: p), (lambda p: p)
        self._frames, self._frame, self._thread = [], -1, 0
        self._rows, self._open = [], set()
        self._console = []
        self._breakpoints = {}                # path -> {0-based line: {"condition", "hit", "log", "on"}}
        self._verified = {}                   # path -> {line: verified}
        self._bp_ids = {}                     # the adapter's id for a breakpoint -> (path, line)
        self._functions = []                  # breakpoints on a function by name: [{"name", "condition", "on"}]
        self._exc_choice = {}                 # exception filter id -> on (the person's choices, kept with the project)
        self._exc_filters = []                # what this debugger offers: [{"filter", "label", "on", "about"}]
        self._watch, self._watch_rows = [], []
        self._threads, self._exception, self._temp = [], "", None
        self._caps, self._told = {}, set()
        self._hover = ("", "")
        self._building, self._keep_console = None, False
        self._where = ("", -1)
        self._launch = None
        self._configured = False

    # -------------------------------------------------------------- what the window shows
    state = Property(str, lambda self: self._state, notify=changed)
    active = Property(bool, lambda self: self._state != "idle", notify=changed)
    attached = Property(bool, lambda self: self._state != "idle" and getattr(self, "_request", "launch") == "attach", notify=changed)
    adapter = Property(str, lambda self: self._adapter, notify=changed)
    reason = Property(str, lambda self: self._reason, notify=changed)
    frames = Property("QVariantList", lambda self: self._frames, notify=changed)
    frame = Property(int, lambda self: self._frame, notify=changed)
    variables = Property("QVariantList", lambda self: self._rows, notify=changed)
    console = Property("QVariantList", lambda self: self._console[-600:], notify=printed)
    output = Property("QVariantList", lambda self: self._console[-600:], notify=printed)       # the same, for QML (where "console" is taken)
    whereFile = Property(str, lambda self: self._where[0], notify=changed)
    whereLine = Property(int, lambda self: self._where[1], notify=changed)
    threads = Property("QVariantList", lambda self: self._threads if len(self._threads) > 1 else [], notify=changed)
    thread = Property(int, lambda self: self._thread, notify=changed)
    exception = Property(str, lambda self: self._exception, notify=changed)
    watches = Property("QVariantList", lambda self: self._watch_rows, notify=changed)
    exceptionFilters = Property("QVariantList", lambda self: self._exc_filters, notify=changed)
    functionBreakpoints = Property("QVariantList", lambda self: [dict(f, index=i) for i, f in enumerate(self._functions)], notify=changed)
    canSetValue = Property(bool, lambda self: bool(self._caps.get("supportsSetVariable")), notify=changed)
    hoverExpression = Property(str, lambda self: self._hover[0], notify=changed)
    hoverValue = Property(str, lambda self: self._hover[1], notify=changed)

    # -------------------------------------------------------------- breakpoints
    @staticmethod
    def _entry(raw) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        return {"condition": str(raw.get("condition") or "")[:500], "hit": str(raw.get("hit") or "")[:60], "log": str(raw.get("log") or "")[:500],
                "on": raw.get("on", True) is not False}

    def lines_for(self, path: str) -> list:
        return sorted(self._breakpoints.get(path, {}))

    def marks_for(self, path: str) -> list:
        """The breakpoints of a file as the gutter draws them: [{line, kind ("stop", "condition", "log", "off"),
        verified (False when the running debugger couldn't place it), condition, hit, log}]."""
        seen = self._verified.get(path, {}) if self._client is not None and self._configured else {}
        out = []
        for line, b in sorted(self._breakpoints.get(path, {}).items()):
            kind = "off" if not b["on"] else "log" if b["log"] else "condition" if b["condition"] or b["hit"] else "stop"
            out.append({"line": line, "kind": kind, "verified": seen.get(line, True) if b["on"] else True, "condition": b["condition"], "hit": b["hit"], "log": b["log"]})
        return out

    def all_breakpoints(self) -> dict:
        """For keeping with the project: a plain breakpoint as its line, one with more to it as a map."""
        out = {}
        for path, lines in self._breakpoints.items():
            if lines:
                out[path] = [line if b == self._entry({}) else dict(b, line=line) for line, b in sorted(lines.items())]
        return out

    def set_all(self, saved: dict) -> None:
        self._breakpoints = {}
        for path, rows in (saved or {}).items():
            got = {}
            for row in rows if isinstance(rows, list) else []:
                try:
                    if isinstance(row, dict):
                        got[int(row["line"])] = self._entry(row)
                    else:
                        got[int(row)] = self._entry({})
                except (KeyError, TypeError, ValueError):
                    continue
            if got:
                self._breakpoints[str(path)] = got

    def saved(self) -> dict:
        """The rest of the debugger's set-up kept with the project: watched expressions, exception choices, function
        breakpoints."""
        return {"watch": list(self._watch), "exceptions": dict(self._exc_choice), "functions": [dict(f) for f in self._functions]}

    def restore(self, saved: dict) -> None:
        saved = saved if isinstance(saved, dict) else {}
        self._watch = [str(w)[:300] for w in saved.get("watch", []) if isinstance(w, str) and w.strip()][:100]
        self._exc_choice = {str(k): bool(v) for k, v in (saved.get("exceptions") or {}).items()} if isinstance(saved.get("exceptions"), dict) else {}
        self._functions = [{"name": str(f.get("name", ""))[:200], "condition": str(f.get("condition") or "")[:500], "on": f.get("on", True) is not False}
                           for f in saved.get("functions", []) if isinstance(f, dict) and str(f.get("name", "")).strip()][:100]
        self._watch_rows = [{"expr": w, "value": "", "error": "", "ref": 0, "depth": 0, "open": False, "watch": i} for i, w in enumerate(self._watch)]
        self.changed.emit()

    def _changed_breakpoints(self, path: str) -> None:
        if self._client and self._configured:
            self._send_breakpoints(path)
        self.changed.emit()

    def toggle(self, path: str, line: int) -> list:
        lines = self._breakpoints.setdefault(path, {})
        if line in lines:
            del lines[line]
        else:
            lines[line] = self._entry({})
        self._changed_breakpoints(path)
        return self.lines_for(path)

    def edit(self, path: str, line: int, condition: str = "", hit: str = "", log: str = "") -> None:
        """A breakpoint's condition (stops only when it's true), hit count (stops on that hit: 5, >= 5, % 5) or
        message (a logpoint: prints the message, {expressions} worked out, and carries on). Made if not there."""
        self._breakpoints.setdefault(path, {})[line] = self._entry({"condition": condition.strip(), "hit": hit.strip(), "log": log.strip(), "on": True})
        self._changed_breakpoints(path)

    def enable(self, path: str, line: int, on: bool) -> None:
        b = self._breakpoints.get(path, {}).get(line)
        if b is not None and b["on"] != bool(on):
            b["on"] = bool(on)
            self._changed_breakpoints(path)

    def remove(self, path: str, line: int) -> None:
        if self._breakpoints.get(path, {}).pop(line, None) is not None:
            self._changed_breakpoints(path)

    def every(self) -> list:
        """Every breakpoint, for the Breakpoints list: [{path, line, kind, condition, hit, log, on}]."""
        out = []
        for path in sorted(self._breakpoints):
            for m in self.marks_for(path):
                out.append(dict(m, path=path, on=m["kind"] != "off"))
        return out

    @Slot(bool)
    def enableAll(self, on: bool) -> None:
        for path, lines in self._breakpoints.items():
            for b in lines.values():
                b["on"] = bool(on)
            if self._client and self._configured:
                self._send_breakpoints(path)
        for f in self._functions:
            f["on"] = bool(on)
        if self._client and self._configured:
            self._send_functions()
        self.changed.emit()

    @Slot()
    def removeAll(self) -> None:
        paths = list(self._breakpoints)
        self._breakpoints, self._functions = {}, []
        if self._client and self._configured:
            for path in paths:
                self._send_breakpoints(path)
            self._send_functions()
        self.changed.emit()

    def shift(self, path: str, at_line: int, delta: int) -> None:
        """Lines were added or removed in a file: breakpoints below keep pointing at the same code."""
        if not delta or path not in self._breakpoints:
            return
        self._breakpoints[path] = {(l + delta if l > at_line else l): b for l, b in self._breakpoints[path].items()
                                   if not (delta < 0 and at_line < l <= at_line - delta)}

    # function breakpoints: stop when a function by that name is entered
    @Slot(str)
    def addFunction(self, name: str) -> None:
        name = name.strip()
        if name and not any(f["name"] == name for f in self._functions):
            self._functions.append({"name": name[:200], "condition": "", "on": True})
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    @Slot(int, bool)
    def enableFunction(self, i: int, on: bool) -> None:
        if 0 <= i < len(self._functions):
            self._functions[i]["on"] = bool(on)
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    @Slot(int)
    def removeFunction(self, i: int) -> None:
        if 0 <= i < len(self._functions):
            self._functions.pop(i)
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    # exceptions: which the program stops on (the debugger's own choices: raised, uncaught, C++'s throw and catch…)
    @Slot(str, bool)
    def chooseException(self, filter_id: str, on: bool) -> None:
        self._exc_choice[filter_id] = bool(on)
        for f in self._exc_filters:
            if f["filter"] == filter_id:
                f["on"] = bool(on)
        if self._client and self._configured:
            self._send_exceptions()
        self.changed.emit()

    # -------------------------------------------------------------- watched expressions
    @Slot(str)
    def addWatch(self, expression: str) -> None:
        expression = expression.strip()
        if not expression or expression in self._watch:
            return
        self._watch.append(expression[:300])
        self._rebuild_watch()

    @Slot(int, str)
    def editWatch(self, i: int, expression: str) -> None:
        if 0 <= i < len(self._watch):
            if expression.strip():
                self._watch[i] = expression.strip()[:300]
            else:
                self._watch.pop(i)
            self._rebuild_watch()

    @Slot(int)
    def removeWatch(self, i: int) -> None:
        if 0 <= i < len(self._watch):
            self._watch.pop(i)
            self._rebuild_watch()

    def _rebuild_watch(self) -> None:
        self._watch_rows = [{"expr": w, "value": "", "error": "", "ref": 0, "depth": 0, "open": False, "watch": i} for i, w in enumerate(self._watch)]
        self._evaluate_watch()
        self.changed.emit()

    def _evaluate_watch(self) -> None:
        if self._client is None or self._state != "stopped":
            for row in self._watch_rows:
                row.update(value="", error="", ref=0)
            return
        for i, expr in enumerate(self._watch):
            def got(body, error, i=i, expr=expr):
                if self._client is None:
                    return
                row = next((r for r in self._watch_rows if r.get("watch") == i and r["expr"] == expr), None)
                if row is None:
                    return
                row.update(value="" if error else str(body.get("result", ""))[:300], shown="" if error else shown(str(body.get("result", ""))[:300]), error=str(error)[:200] if error else "",
                           ref=0 if error else int(body.get("variablesReference", 0) or 0), type=body.get("type", "") if not error else "")
                self.changed.emit()
            args = {"expression": expr, "context": "watch"}
            if self._frame >= 0:
                args["frameId"] = self._frame
            self._client.request("evaluate", args, got)

    @Slot(int)
    def expandWatch(self, i: int) -> None:
        """Open (or close) what a watched value holds."""
        at = next((k for k, r in enumerate(self._watch_rows) if r.get("watch") == i and r["depth"] == 0), -1)
        if at < 0 or self._client is None or not self._watch_rows[at].get("ref"):
            return
        self._tree("_watch_rows", at)

    # -------------------------------------------------------------- a value under the pointer
    @Slot(str)
    def hover(self, expression: str) -> None:
        """What an expression under the pointer holds, while the program is paused (hoverValue, once it's known)."""
        expression = expression.strip()
        if self._client is None or self._state != "stopped" or not expression or len(expression) > 200:
            if self._hover != ("", ""):
                self._hover = ("", "")
                self.changed.emit()
            return

        def got(body, error):
            self._hover = (expression, "" if error else str(body.get("result", ""))[:600])
            self.hovered.emit(*self._hover)
            self.changed.emit()
        args = {"expression": expression, "context": "hover" if self._caps.get("supportsEvaluateForHovers", True) else "repl"}
        if self._frame >= 0:
            args["frameId"] = self._frame
        self._client.request("evaluate", args, got)

    def local_values(self) -> dict:
        """The current frame's first scope (its locals) as name -> value, for the values shown beside the code."""
        out, inside = {}, False
        for row in self._rows:
            if row["depth"] == 0:
                if inside:
                    break
                inside = row.get("open", False)
                continue
            if inside and row["depth"] == 1:
                out[row["name"]] = row["value"]
        return out

    # -------------------------------------------------------------- threads, running to a line, changing a value
    @Slot(int)
    def pickThread(self, thread_id: int) -> None:
        if self._client is None or self._state != "stopped" or thread_id == self._thread:
            return
        self._thread = thread_id
        self._fetch_stack()
        self.changed.emit()

    def run_to(self, path: str, line: int) -> bool:
        """Carry on to a line (a breakpoint there for this once), while paused."""
        if self._client is None or self._state != "stopped":
            return False
        self._temp = (path, line)
        self._send_breakpoints(path)
        self._go("continue")
        return True

    @Slot(int, str, str)
    def setValue(self, parent: int, name: str, value: str) -> None:
        """Give a variable another value in the paused program (where the debugger can)."""
        if self._client is None or self._state != "stopped" or not self._caps.get("supportsSetVariable"):
            self._say("This debugger can't change a variable's value." if self._caps and not self._caps.get("supportsSetVariable") else "Pause the program first.", "error")
            return

        def got(body, error):
            if error:
                self._say(f"Couldn't set {name}: {error}", "error")
                return
            for row in self._rows:
                if row.get("parent") == parent and row["name"] == name:
                    row["value"] = str(body.get("value", value))[:300]
            self._say(f"{name} = {body.get('value', value)}", "result")
            self._evaluate_watch()
            self.changed.emit()
        self._client.request("setVariable", {"variablesReference": int(parent), "name": name, "value": value}, got)

    def _say(self, text: str, kind: str = "console") -> None:
        for line in text.rstrip("\n").split("\n"):
            self._console.append({"text": line, "kind": kind})
        self.printed.emit()

    # -------------------------------------------------------------- starting and stopping
    def start(self, argv: list, launch: dict, name: str, cwd: str, request: str = "launch", what: str = "", helper=None, after: list = (), paths=None) -> None:
        """Start a program under the debugger ("launch"), or join one already running ("attach": stopping the
        debugger then leaves the program running). `helper` is a process that must live as long as the session (the
        ssh that runs the program on another computer); `after` are commands for the debugger's own prompt once it
        has joined (GDB's "set substitute-path …"). `paths` is (there, here): two functions turning a file's path
        on this computer into its path where the debugger runs (another computer, a container) and back."""
        keep, self._keep_console = getattr(self, "_keep_console", False), False
        self.stop(quiet=True)
        self._console, self._frames, self._rows, self._open = (self._console if keep else []), [], [], set()
        self._caps, self._told, self._bp_ids, self._verified, self._temp, self._threads, self._exception = {}, set(), {}, {}, None, [], ""
        self._adapter, self._state, self._reason, self._configured = name, "starting", "", False
        self._awaiting_game = name == "Godot" and request == "launch"
        self._launch = (argv, launch, name, cwd, request, what, None, tuple(after), paths)
        self._there, self._here = paths or ((lambda p: p), (lambda p: p))
        self._request, self._helper, self._after, self._joined = request, helper, list(after), False
        self._say((f"Attaching to {what or 'the program'} with {name}…" if request == "attach" else f"Starting {what or launch.get('program', '')} with {name}…"), "info")
        self._client = DapClient(argv, cwd, self)
        self._client.event.connect(self._event)
        self._client.gone.connect(self._ended)
        self._client.request("initialize", {"clientID": "huginn-code", "clientName": "Sunna Forge", "adapterID": name.lower(), "pathFormat": "path",
                                            "linesStartAt1": True, "columnsStartAt1": True, "supportsVariableType": True, "supportsRunInTerminalRequest": False,
                                            "locale": "en"}, self._initialized)
        self.changed.emit()

    def _initialized(self, body: dict, error) -> None:
        if error:
            self._fail(f"The debugger didn't start: {error}")
            return
        self._caps = body if isinstance(body, dict) else {}
        self._exc_filters = []
        for f in self._caps.get("exceptionBreakpointFilters") or []:
            if isinstance(f, dict) and f.get("filter"):
                fid = str(f["filter"])
                self._exc_filters.append({"filter": fid, "label": str(f.get("label") or fid), "about": str(f.get("description") or ""),
                                          "on": self._exc_choice.get(fid, bool(f.get("default", False)))})
        self.changed.emit()
        attach = self._request == "attach"

        def started(body, error):
            if attach and self._adapter == "Godot":
                if error == "not_running":
                    self._fail("No game is connected to the editor. " + GODOT_ATTACH_HELP)
                    return
                if not error:
                    self._say("Attached. If the game started paused, press F5 once to continue.", "info")
            if error:
                self._fail((f"Couldn't attach: {error}" + (". " + ptrace_note() if "ptrace" in str(error).lower() or "permitted" in str(error).lower() else "")) if attach
                           else f"The program didn't start: {error}")
                return
            if self._awaiting_game and self._early_exit:
                self._launch_timer.start(GODOT_LAUNCH_GRACE_MS)
            self._awaiting_game = False
            for line in self._after:                                   # (GDB's own commands, at its prompt)
                self._client.request("evaluate", {"expression": line, "context": "repl"}, lambda b, e: None)
        self._client.request(self._request, self._launch[1], started)

    def _configure(self) -> None:
        self._configured = True                                         # (before sending: run_to's and the gutter's checks)
        for path in list(self._breakpoints):
            self._send_breakpoints(path)
        self._send_functions()
        self._send_exceptions()
        self._client.request("configurationDone", {}, lambda b, e: None)
        self._state = "running"
        self.changed.emit()

    def _tell_once(self, what: str, text: str) -> None:
        if what not in self._told:
            self._told.add(what)
            self._say(text, "info")

    def _send_breakpoints(self, path: str) -> None:
        entries = self._breakpoints.get(path, {})
        caps, sent = self._caps, []
        for line, b in sorted(entries.items()):
            if not b["on"]:
                continue
            item = {"line": line + 1}
            if b["log"]:
                if not caps.get("supportsLogPoints"):
                    # (a logpoint that stopped instead would be a breakpoint nobody asked for: it's left out)
                    self._tell_once("log", f"{self._adapter} can't log messages at breakpoints, so logpoints are left out while it runs.")
                    continue
                item["logMessage"] = b["log"]
            if b["condition"]:
                if caps.get("supportsConditionalBreakpoints"):
                    item["condition"] = b["condition"]
                else:
                    self._tell_once("condition", f"{self._adapter} can't check conditions: breakpoints with one stop every time.")
            if b["hit"]:
                if not caps.get("supportsHitConditionalBreakpoints"):
                    self._tell_once("hit", f"{self._adapter} can't count hits: breakpoints with a hit count stop every time.")
                elif self._adapter == "GDB":
                    # GDB takes the number as how many times to pass by first (5 stops on the sixth); VS Code's 5 is
                    # the fifth, as debugpy and LLDB count. Only a plain number is understood there.
                    n = re.fullmatch(r"\s*(?:==\s*)?(\d+)\s*", b["hit"])
                    if n:
                        item["hitCondition"] = str(max(0, int(n.group(1)) - 1))
                    else:
                        self._tell_once("hit-form", "GDB counts hits only as a plain number (5: the fifth time); a breakpoint with another kind of count stops every time.")
                else:
                    item["hitCondition"] = b["hit"]
            sent.append(item)
        temp = self._temp if self._temp and self._temp[0] == path else None
        if temp and not any(i["line"] == temp[1] + 1 for i in sent):
            sent.append({"line": temp[1] + 1})
        asked = [i["line"] - 1 for i in sent]

        def got(body, error):
            if error or self._client is None:
                return
            seen = {}
            for line, b in zip(asked, body.get("breakpoints", [])):
                seen[line] = bool(b.get("verified"))
                if b.get("id") is not None:
                    self._bp_ids[b["id"]] = (path, line)
            self._verified[path] = seen
            self.changed.emit()
        self._client.request("setBreakpoints", {"source": {"path": self._there(path) or path, "name": Path(path).name}, "breakpoints": sent,
                                                "lines": [i["line"] for i in sent]}, got)

    def _send_functions(self) -> None:
        if self._client is None:
            return
        on = [f for f in self._functions if f["on"]]
        if not self._caps.get("supportsFunctionBreakpoints"):
            if on:
                self._tell_once("functions", f"{self._adapter} can't stop at a function by name: those breakpoints wait for another debugger.")
            return
        rows = [dict({"name": f["name"]}, **({"condition": f["condition"]} if f["condition"] and self._caps.get("supportsConditionalBreakpoints") else {})) for f in on]
        self._client.request("setFunctionBreakpoints", {"breakpoints": rows}, lambda b, e: self._say(f"Function breakpoints: {e}", "error") if e else None)

    def _send_exceptions(self) -> None:
        if self._client is None or not self._exc_filters:
            return
        self._client.request("setExceptionBreakpoints", {"filters": [f["filter"] for f in self._exc_filters if f["on"]]}, lambda b, e: None)

    def _fail(self, text: str) -> None:
        self._say(text, "error")
        self.said.emit(text, True)
        self.stop(quiet=True)

    def build_first(self, argv: list, cwd: str, what: str, then) -> None:
        """Build before debugging (C#'s dotnet build): its output in the console; `then` once it has worked."""
        self.stop(quiet=True)
        self._console, self._state, self._adapter = [], "starting", ""
        self._reason = f"Building {what}…"
        self._say("Building first: " + " ".join(argv), "info")
        proc = QProcess(self)
        proc.setWorkingDirectory(cwd)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)

        def out():
            for line in bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
                if line.strip():
                    self._say(line, "error" if ": error " in line else "out")

        def done(code, _status=None):
            if self._building is not proc:
                return                                              # (stopped while it built)
            self._building = None
            proc.deleteLater()
            if code == 0:
                self._keep_console = True
                self._state, self._reason = "idle", ""
                then()
            else:
                self._say("The build failed: the errors are above. Fix them, then press F5 again.", "error")
                self.said.emit("The build failed: see the Debug console.", True)
                self._idle()
        proc.readyReadStandardOutput.connect(out)
        proc.finished.connect(done)
        proc.errorOccurred.connect(lambda e: done(127) if e == QProcess.ProcessError.FailedToStart else None)
        self._building = proc
        proc.start(argv[0], argv[1:])
        self.changed.emit()

    @Slot()
    def stop(self, quiet: bool = False) -> None:
        building, self._building = getattr(self, "_building", None), None
        if building is not None:
            building.kill()
            building.waitForFinished(1500)
            if not quiet:
                self._say("Stopped the build.", "info")
        if self._client is not None:
            client, self._client = self._client, None
            client.gone.disconnect()
            terminate = self._request != "attach"
            confirmed = False
            try:
                if self._adapter == "Godot":
                    confirmed = client.disconnect_godot(terminate)
                else:
                    client.request("disconnect", {"terminateDebuggee": terminate})
                    client.proc.waitForBytesWritten(300)
                    confirmed = True
            except RuntimeError:
                pass
            client.stop()
            client.deleteLater()
            if not quiet and not confirmed:
                self._say("The debugger didn't confirm disconnecting. Check the game in the editor.", "error")
            elif not quiet:
                self._say("Stopped." if terminate else "Detached: the program is still running.", "info")
        self._end_helper()
        self._idle()

    def _idle(self) -> None:
        self._launch_timer.stop()
        self._awaiting_game = self._early_exit = False
        self._state, self._frames, self._rows, self._where, self._frame = "idle", [], [], ("", -1), -1
        self._threads, self._exception, self._hover, self._temp = [], "", ("", ""), None
        self._evaluate_watch()
        self.changed.emit()

    @Slot()
    def restart(self) -> None:
        if self._launch and getattr(self, "_request", "launch") == "launch":
            self.start(*self._launch[:4], paths=self._launch[8])

    def _end_helper(self) -> None:
        helper, self._helper = getattr(self, "_helper", None), None
        if helper is not None:
            try:
                helper.terminate()
                helper.wait(2)
            except Exception:                                         # noqa: BLE001 (gone already, or not ours to wait for)
                try:
                    helper.kill()
                except Exception:                                     # noqa: BLE001
                    pass

    def _ended(self) -> None:
        self._end_helper()
        if self._client is not None:
            self._client.deleteLater()
            self._client = None
            self._say("The program finished.", "info")
        self._idle()

    # -------------------------------------------------------------- what the program tells us
    def _game_missing(self) -> None:
        # A launch acknowledgement alone doesn't mean the game connected.
        message = "The game seems to have exited before connecting. Check Godot’s output."
        self._say(message, "error")
        self.said.emit(message, True)
        self._event("terminated", {})

    def _event(self, name: str, body: dict) -> None:
        # Godot can report the previous game exiting before announcing this one.
        if self._awaiting_game and name in ("exited", "terminated"):
            self._early_exit = True
            return
        if name in ("process", "stopped"):
            self._launch_timer.stop()
            self._awaiting_game = self._early_exit = False
        if name == "initialized":
            self._configure()
        elif name == "stopped":
            if getattr(self, "_request", "launch") == "attach" and not getattr(self, "_joined", False) and body.get("reason") not in ("breakpoint", "step", "exception", "pause", "function breakpoint"):
                # GDB holds a program still when it joins it. Its breakpoints can be placed now that the program's
                # own files are known, and then it is let go on.
                self._joined = True
                for path in list(self._breakpoints):
                    self._send_breakpoints(path)
                self._thread = body.get("threadId") or self._thread or 1
                self._client.request("continue", {"threadId": self._thread}, lambda b, e: None)
                self._state = "running"
                self.changed.emit()
                return
            self._state = "stopped"
            reason = body.get("reason", "")
            self._reason = {"breakpoint": "Paused at a breakpoint", "step": "Paused after a step", "exception": "Paused on an exception",
                            "pause": "Paused", "entry": "Paused at the start", "function breakpoint": "Paused at a function",
                            "goto": "Paused at the line"}.get(reason, "Paused")
            if body.get("text") or body.get("description"):
                self._reason += ": " + (body.get("text") or body.get("description"))
            self._thread = body.get("threadId") or self._thread or 1
            if self._temp is not None:                                 # (run to a line: its one-time breakpoint goes)
                path, self._temp = self._temp[0], None
                self._send_breakpoints(path)
            self._exception = ""
            if reason == "exception":
                self._exception = str(body.get("text") or body.get("description") or "An exception")[:400]
                if self._caps.get("supportsExceptionInfoRequest"):
                    def info(b, e):
                        if not e and self._client is not None:
                            what = b.get("exceptionId") or ""
                            said = b.get("description") or (b.get("details") or {}).get("message") or ""
                            self._exception = (f"{what}: {said}" if what and said and what not in said else said or what or self._exception)[:400]
                            self.changed.emit()
                    self._client.request("exceptionInfo", {"threadId": self._thread}, info)
            self._fetch_stack()
            self._fetch_threads()
            self.changed.emit()
        elif name == "continued":
            self._state, self._frames, self._rows, self._where, self._exception, self._hover = "running", [], [], ("", -1), "", ("", "")
            self._evaluate_watch()
            self.changed.emit()
        elif name == "breakpoint":
            b = body.get("breakpoint") or {}
            place = self._bp_ids.get(b.get("id"))
            if place is not None and "verified" in b:
                self._verified.setdefault(place[0], {})[place[1]] = bool(b.get("verified"))
                self.changed.emit()
        elif name == "output":
            cat = body.get("category", "console")
            if cat != "telemetry" and body.get("output"):
                self._say(body["output"], {"stderr": "error", "stdout": "out", "important": "error"}.get(cat, "console"))
        elif name in ("terminated", "exited"):
            if name == "exited":
                self._say(f"The program finished (exit code {body.get('exitCode', 0)}).", "info")
            if name == "terminated":
                if self._client is not None:
                    client, self._client = self._client, None
                    client.gone.disconnect()
                    client.stop()
                    client.deleteLater()
                self._idle()
        elif name == "thread" and body.get("reason") == "started" and not self._thread:
            self._thread = body.get("threadId", 1)

    def _fetch_threads(self) -> None:
        def got(body, error):
            if error or self._client is None:
                return
            self._threads = [{"id": t.get("id"), "name": str(t.get("name") or f"Thread {t.get('id')}")[:80]} for t in body.get("threads", []) if t.get("id") is not None][:200]
            self.changed.emit()
        self._client.request("threads", {}, got)

    def _fetch_stack(self) -> None:
        def got(body, error):
            if error or self._client is None:
                return
            frames = []
            for f in body.get("stackFrames", []):
                src = f.get("source") or {}
                if src.get("path"):
                    src = dict(src, path=self._here(src["path"]) or src["path"])       # (a file over there that isn't in the project keeps its own path)
                frames.append({"id": f.get("id"), "name": f.get("name", "?"), "file": src.get("path", ""), "short": Path(src.get("path", "") or src.get("name", "")).name,
                               "line": max(0, int(f.get("line", 1)) - 1)})
            self._frames = frames
            mine = next((f for f in frames if f["file"]), frames[0] if frames else None)
            if mine:
                self.selectFrame(mine["id"])
            self.changed.emit()
        self._client.request("stackTrace", {"threadId": self._thread, "startFrame": 0, "levels": 40}, got)

    @Slot(int)
    def selectFrame(self, frame_id: int) -> None:
        f = next((x for x in self._frames if x["id"] == frame_id), None)
        if f is None or self._client is None:
            return
        self._frame = frame_id
        self._where = (f["file"], f["line"])
        if f["file"]:
            self.landed.emit(f["file"], f["line"])
        self._open = set()

        def got(body, error):
            if error or self._client is None:
                return
            scopes = body.get("scopes", [])
            self._rows = [{"ref": s.get("variablesReference", 0), "name": s.get("name", ""), "value": "", "type": "", "depth": 0, "scope": True,
                           "expandable": s.get("variablesReference", 0) > 0, "open": False} for s in scopes]
            self.changed.emit()
            for row in self._rows:                                   # open the first scope (the locals) straight away
                if row["expandable"] and not s_is_big(row["name"]):
                    self.expand(row["ref"])
                    break
        self._client.request("scopes", {"frameId": frame_id}, got)
        self._evaluate_watch()
        self.changed.emit()

    @Slot(int)
    def expand(self, ref: int) -> None:
        """Open (or close) a scope or a variable that holds others."""
        if self._client is None or ref <= 0:
            return
        at = next((i for i, r in enumerate(self._rows) if r["ref"] == ref), -1)
        if at >= 0:
            self._tree("_rows", at)

    def _tree(self, which: str, at: int) -> None:
        """Open or close row `at` of a list of rows (which: "_rows", the variables, or "_watch_rows"): what it
        holds is fetched and put under it, a level deeper."""
        rows = getattr(self, which)
        row = rows[at]
        put = lambda new: setattr(self, which, new)                   # noqa: E731
        if row.get("open"):                                          # close: drop everything deeper that follows
            end = at + 1
            while end < len(rows) and rows[end]["depth"] > row["depth"]:
                end += 1
            row["open"] = False
            put(rows[:at + 1] + rows[end:])
            self.changed.emit()
            return
        ref = row.get("ref", 0)

        def got(body, error):
            if error or self._client is None:
                return
            current = getattr(self, which)
            i = next((k for k, r in enumerate(current) if r is row), -1)
            if i < 0:
                return
            kids = [{"ref": v.get("variablesReference", 0), "name": v.get("name", ""), "value": str(v.get("value", ""))[:300], "shown": shown(str(v.get("value", ""))[:300]), "type": v.get("type", ""),
                     "depth": row["depth"] + 1, "scope": False, "expandable": v.get("variablesReference", 0) > 0, "open": False, "parent": ref,
                     "expr": v.get("evaluateName") or v.get("name", ""), "error": ""}
                    for v in body.get("variables", []) if not (v.get("name", "").startswith("__") and v.get("name", "").endswith("__")) and v.get("name") != "special variables"]
            row["open"] = True
            put(current[:i + 1] + kids[:500] + current[i + 1:])
            # Godot groups script fields under Members alongside engine categories.
            # Follow only this one level, even for objects that refer to themselves.
            if self._adapter == "Godot" and row.get("type") == "Object":
                for offset, child in enumerate(kids[:500], 1):
                    if child["type"] == "Category" and child["name"] == "Members" and child["expandable"]:
                        self._tree(which, i + offset)
                        break
            self.changed.emit()
        self._client.request("variables", {"variablesReference": ref}, got)

    # -------------------------------------------------------------- stepping
    def _go(self, command: str) -> None:
        if self._client is None or (self._state != "stopped" and command != "pause"):
            return
        args = {"threadId": self._thread}
        self._client.request(command, args, lambda b, e: self._say(f"{command} didn't work: {e}", "error") if e else None)
        if command != "pause":
            self._state, self._frames, self._rows, self._where = "running", [], [], ("", -1)
            self.changed.emit()

    @Slot()
    def resume(self) -> None:
        # A hand-started game can be waiting without a DAP stopped event.
        if self._client and self._adapter == "Godot" and self._request == "attach" and self._state == "running":
            self._client.request("continue", {"threadId": 1})
            return
        self._go("continue")

    @Slot()
    def stepOver(self) -> None:
        self._go("next")

    @Slot()
    def stepIn(self) -> None:
        self._go("stepIn")

    @Slot()
    def stepOut(self) -> None:
        self._go("stepOut")

    @Slot()
    def pause(self) -> None:
        self._go("pause")

    @Slot(str)
    def evaluate(self, expression: str) -> None:
        """Work out an expression in the stopped program (or say it can't while it runs)."""
        expression = expression.strip()
        if not expression:
            return
        self._say("› " + expression, "input")
        if self._client is None:
            self._say("Nothing is being debugged.", "error")
            return

        def got(body, error):
            self._say(str(error) if error else str(body.get("result", "")), "error" if error else "result")
        args = {"expression": expression, "context": "repl"}
        if self._frame >= 0:
            args["frameId"] = self._frame
        self._client.request("evaluate", args, got)

    @Slot()
    def clearConsole(self) -> None:
        self._console = []
        self.printed.emit()


def s_is_big(name: str) -> bool:
    """Globals and the like are opened only when asked: there's a lot in them."""
    return name.lower() in ("globals", "global", "registers", "module")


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
