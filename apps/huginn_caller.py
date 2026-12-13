"""Whether a program asking over the session bus is one of Huginn's own: the same rule the compositor applies to its
own D-Bus methods (compositor/src/dbus.rs, huginn_program), for services written in Python (the phone link).

One of Huginn's programs is a Huginn binary (/usr/bin/huginn*, /usr/libexec/huginn*, /usr/lib/huginn*) or the
system's Python running a script from Huginn's own folders (/usr/share/huginn-apps, -shell, -os), with nothing slipped
into it through its environment (LD_PRELOAD, PYTHONPATH and the like). Programs of the same person can still do much
else as that person; this keeps any program at all from driving Huginn's services through their front door.
"""
import os

FOLDERS = ("/usr/share/huginn-apps/", "/usr/share/huginn-shell/", "/usr/share/huginn-os/")
BINARIES = ("/usr/bin/huginn", "/usr/libexec/huginn", "/usr/lib/huginn")
SLIPPED = (b"LD_PRELOAD=", b"LD_AUDIT=", b"PYTHONPATH=", b"PYTHONHOME=", b"PYTHONSTARTUP=", b"PYTHONINSPECT=", b"PYTHONEXECUTABLE=")


def judge(exe: str, cmdline: bytes, environ: bytes) -> bool:
    """The rule itself, on what /proc says of a process: its program, its arguments and its environment (each
    NUL-separated, as /proc gives them)."""
    if any(v.startswith(k) and len(v) > len(k) for v in environ.split(b"\0") for k in SLIPPED):
        return False
    if exe.startswith(BINARIES):
        return True
    if not exe.startswith("/usr/bin/python3"):
        return False
    args = iter(cmdline.split(b"\0")[1:])
    for arg in args:
        if arg in (b"-c", b"-m", b"-"):
            return False
        if arg in (b"-W", b"-X"):
            next(args, None)
        elif arg.startswith(b"-"):
            continue
        else:
            script = arg.decode("utf-8", "replace")
            return script.startswith(FOLDERS) and "/../" not in script
    return False


def huginn_program(pid: int) -> bool:
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            cmdline = fh.read()
        with open(f"/proc/{pid}/environ", "rb") as fh:
            environ = fh.read()
    except OSError:
        return False
    return judge(exe, cmdline, environ)


class Gate:
    """For a Gio D-Bus service: is this sender (a unique bus name) one of Huginn's programs? Asked of the bus once per
    sender (a unique name is never used again on a bus)."""

    def __init__(self, bus):
        self.bus, self.known = bus, {}

    def allows(self, sender: str) -> bool:
        if not sender:
            return False
        if sender not in self.known:
            from gi.repository import GLib
            try:
                pid = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                                         GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"), 0, 2000, None).unpack()[0]
            except Exception:                                    # noqa: BLE001  (gone already, or the bus said no)
                return False
            if len(self.known) > 512:
                self.known.clear()
            self.known[sender] = huginn_program(int(pid))
        return self.known[sender]
