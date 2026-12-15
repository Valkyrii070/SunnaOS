"""Carries a language-server conversation between Code (standard input and output) and a helper that listens on a
port instead. Godot is the one that does: while a project is open in its editor it answers GDScript questions on
127.0.0.1:6005. When the editor isn't open, Forge starts Godot itself, without a window, just for this (--start).
    python3 huginn_lsp_tcp.py <host> <port>
    python3 huginn_lsp_tcp.py --start <port> -- <command…>    start the helper, wait for it to listen on 127.0.0.1:<port>
                                                               (five minutes at most: a first start imports the project),
                                                               and stop it when the conversation ends (or this does)
Ends (with 1) when the port can't be reached, and when either side closes."""
import os
import signal
import socket
import subprocess
import sys
import threading
import time


def port_open(host: str, port: int, wait: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=wait):
            return True
    except OSError:
        return False


def free_port() -> int:
    """A port nothing listens on, in the range Godot takes for --lsp-port (1025-49150); 0 when none came."""
    for _ in range(50):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if 1025 <= port <= 49150:
            return port
    return 0


def _tree(pid: int) -> set:
    """A process and everything it started (flatpak's Godot is a grandchild)."""
    kids = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                with open(f"/proc/{entry}/stat", "rb") as fh:
                    ppid = int(fh.read().rsplit(b")", 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(entry))
            except (OSError, ValueError, IndexError):
                continue
    out, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in out:
            out.add(p)
            todo += kids.get(p, [])
    return out


def _listening(port: int) -> dict:
    """The sockets listening on <port> on this computer, from /proc: {"socket:[inode]": owner's uid}."""
    out = {}
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as fh:
                next(fh)
                for line in fh:
                    f = line.split()
                    try:
                        local, state, uid, inode = f[1], f[3], int(f[7]), f[9]
                    except (IndexError, ValueError):
                        continue
                    if state == "0A" and local.rsplit(":", 1)[1] == f"{port:04X}":
                        out[f"socket:[{inode}]"] = uid
        except (OSError, StopIteration):
            continue
    return out


def listener_mine(port: int) -> bool:
    """Whether what listens on <port> belongs to you (every socket listening there is yours, as /proc says), not
    another user's program that took the port first to be sent your code. False when /proc can't say."""
    owners = _listening(port)
    return bool(owners) and all(uid == os.getuid() for uid in owners.values())


def listener_is(port: int, pid: int) -> bool:
    """Whether what listens on 127.0.0.1:<port> is this process (or one it started), not another program that took
    the port in the moment between picking it and the helper starting."""
    inodes = set(_listening(port))
    if not inodes:
        return False
    for p in _tree(pid):
        try:
            for fd in os.listdir(f"/proc/{p}/fd"):
                try:
                    if os.readlink(f"/proc/{p}/fd/{fd}") in inodes:
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def _die_with_parent(bridge_pid: int) -> None:
    # The child inherits the bridge's Python signal handler until exec.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    try:                                                     # (PR_SET_PDEATHSIG: if this bridge is killed, so is the helper)
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    except (OSError, AttributeError):
        pass
    # The bridge can die between fork and prctl, before the kernel starts watching it.
    if os.getppid() != bridge_pid:
        os._exit(1)


def start(port: int, cmd: list, wait: float = 300):
    """The helper started (its own process group, no window, its talk to a log), and whether it listens in time."""
    log_dir = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "huginn")
    try:
        os.makedirs(log_dir, exist_ok=True)
        log = open(os.path.join(log_dir, "godot-helper.log"), "ab")
    except OSError:
        log = subprocess.DEVNULL
    try:
        bridge_pid = os.getpid()
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                                preexec_fn=lambda: _die_with_parent(bridge_pid))
    except OSError as e:
        print(f"the helper didn't start ({e})", file=sys.stderr)
        return None, False
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if proc.poll() is not None:
            print(f"the helper stopped while starting (exit {proc.returncode})", file=sys.stderr)
            return proc, False
        if port_open("127.0.0.1", port):
            if listener_is(port, proc.pid):
                return proc, True
            print("another program is listening on the helper's port, so it isn't spoken to", file=sys.stderr)
            return proc, False
        time.sleep(0.25)
    print("the helper didn't start listening in time", file=sys.stderr)
    return proc, False


def stop(proc) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(5)
    except (OSError, subprocess.TimeoutExpired):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass


def main() -> int:
    helper = None
    if sys.argv[1:2] == ["--start"]:
        if len(sys.argv) < 5 or not sys.argv[2].isdigit() or sys.argv[3] != "--" or not 1024 < int(sys.argv[2]) < 65536:
            print("usage: huginn_lsp_tcp.py --start <port> -- <command…>", file=sys.stderr)
            return 2
        for sig in (signal.SIGTERM, signal.SIGHUP):          # (Forge stopping the bridge stops the helper too)
            signal.signal(sig, lambda *_: (stop(helper), os._exit(0)))
        helper, up = start(int(sys.argv[2]), sys.argv[4:])
        if not up:
            stop(helper)
            return 1
        try:
            return bridge("127.0.0.1", int(sys.argv[2]))
        finally:
            stop(helper)
    if len(sys.argv) != 3 or not sys.argv[2].isdigit() or not 0 < int(sys.argv[2]) < 65536 or sys.argv[1] not in ("127.0.0.1", "localhost", "::1"):
        print("usage: huginn_lsp_tcp.py 127.0.0.1 <port>   (this computer only)", file=sys.stderr)
        return 2
    if not _listening(int(sys.argv[2])):                     # (asked of /proc, not by connecting: nothing is sent to anyone)
        print(f"nothing is listening on {sys.argv[1]}:{sys.argv[2]} (or this computer can't say whose it is), so it isn't sent your code", file=sys.stderr)
        return 1
    if not listener_mine(int(sys.argv[2])):
        print(f"what listens on port {sys.argv[2]} isn't yours (another user's program), so it isn't sent your code", file=sys.stderr)
        return 1
    return bridge(sys.argv[1], int(sys.argv[2]))


def bridge(host: str, port: int) -> int:
    try:
        sock = socket.create_connection((host, port), timeout=3)
    except (OSError, OverflowError) as e:
        print(f"nothing is listening on {host}:{port} ({e})", file=sys.stderr)
        return 1
    sock.settimeout(1)                                       # (woken each second, so Code closing its side is seen)

    def to_helper():
        try:
            while True:
                data = os.read(0, 65536)
                if not data:
                    break
                sock.sendall(data)
        except OSError:
            pass
        # Code has finished speaking: the helper is told so, and given a moment to finish its answer
        closed.set()
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    closed = threading.Event()
    threading.Thread(target=to_helper, daemon=True).start()
    quiet_since = None
    try:
        while True:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                if closed.is_set():                          # Code is gone: the helper's last answer gets two seconds
                    quiet_since = quiet_since or time.monotonic()
                    if time.monotonic() - quiet_since > 2:
                        break
                continue
            if not data:
                break
            view = memoryview(data)
            while view:                                       # (a pipe takes part of a big answer at a time: all of it goes)
                n = os.write(1, view)
                view = view[n:]
    except OSError:
        pass
    finally:
        sock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
