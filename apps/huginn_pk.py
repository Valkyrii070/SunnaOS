#!/usr/bin/env python3
"""Ubuntu's packages put in and taken out through PackageKit, asking the person at the computer for the password.

pkgcli (PackageKit 1.3's command line) only lets polkit ask for a password when it runs in a terminal. Started by an
app it has none, so polkit isn't allowed to ask and PackageKit answers "Failed to obtain authentication" (seen on an
installed Huginn OS, 2026-11-29: adding a language in Code). Newer PackageKit made every client non-interactive
unless it says otherwise. This speaks to PackageKit over D-Bus itself and says "interactive=true", as GNOME
Software and KDE's Discover do, so polkit asks Huginn's password prompt (huginn_polkit.py).

    huginn_pk.py refresh
    huginn_pk.py install [--refresh] PACKAGE…
    huginn_pk.py remove PACKAGE…

Exit 0 when done. Otherwise the last line printed says why, in a sentence. Progress goes to stdout as it happens.

The numbers are PackageKit's own (pk-enum.h): filters and transaction flags are bitfields (1 << the enum)."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BUS_NAME, BUS_PATH = "org.freedesktop.PackageKit", "/org/freedesktop/PackageKit"
TRANSACTION = "org.freedesktop.PackageKit.Transaction"
FILTER_NONE, FILTER_INSTALLED = 1 << 1, 1 << 2
FLAG_ONLY_TRUSTED = 1 << 1
INFO_INSTALLED, INFO_AVAILABLE = 1, 2
DOING = {10: "Downloading", 11: "Updating", 12: "Putting in", 13: "Taking out"}       # a Package signal's info, mid-way
EXIT_SUCCESS, EXIT_CANCELLED = 1, 3
PACKAGE = re.compile(r"[a-z0-9][a-z0-9.+-]{0,99}")


def command(verb: str, packages=(), refresh: bool = False) -> list:
    """The command line for this: what apps run (and show the last line of)."""
    return [sys.executable or "python3", str(Path(__file__).with_name("huginn_pk.py")), verb,
            *(["--refresh"] if refresh and verb == "install" else []), *packages]


def hints() -> list:
    lang = os.environ.get("LC_ALL") or os.environ.get("LANG") or "C.UTF-8"
    return ["interactive=true", "background=false", f"locale={lang}"]


def pick(found: list, names: list, arch: str) -> tuple:
    """From Resolve's packages [(info, id)]: ([ids to put in], [names already in], [names Ubuntu doesn't have]).
    An id is "name;version;arch;data"; this computer's own architecture first, then "all"."""
    ids, have, missing = [], [], []
    for name in names:
        mine = [(info, pid) for info, pid in found if pid.split(";", 1)[0] == name]
        if any(info == INFO_INSTALLED for info, _ in mine):
            have.append(name)
            continue
        avail = [pid for info, pid in mine if info == INFO_AVAILABLE]
        best = next((p for p in avail if p.split(";")[2:3] == [arch]), None) or next((p for p in avail if p.split(";")[2:3] == ["all"]), None)
        if best:
            ids.append(best)
        else:
            missing.append(name)
    return ids, have, missing


class PackageKit:
    """One D-Bus connection to PackageKit; each step is a transaction of its own."""

    def __init__(self, bus=None):
        import gi
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        _ = gi

    def transaction(self, method: str, args, signature: str, say=print) -> tuple:
        """Runs one transaction: (exit code, error details or "", [(info, package id)] it reported)."""
        Gio, GLib = self.Gio, self.GLib
        path = self.bus.call_sync(BUS_NAME, BUS_PATH, BUS_NAME, "CreateTransaction", None, GLib.VariantType("(o)"),
                                  Gio.DBusCallFlags.NONE, 30000, None).unpack()[0]
        loop = GLib.MainLoop()
        out = {"exit": 0, "error": "", "packages": [], "last": ""}

        def signal(_bus, _sender, _path, _iface, member, params):
            p = params.unpack()
            if member == "Package":
                out["packages"].append((p[0], p[1]))
                line = f"{DOING[p[0]]} {p[1].split(';', 1)[0]}" if p[0] in DOING else ""
                if line and line != out["last"]:
                    out["last"] = line
                    say(line)
            elif member == "ErrorCode":
                out["error"] = p[1]
            elif member == "Finished":
                out["exit"] = p[0]
                loop.quit()
            elif member == "Destroy":
                loop.quit()

        sub = self.bus.signal_subscribe(BUS_NAME, TRANSACTION, None, path, None, Gio.DBusSignalFlags.NONE, signal)
        try:
            self.bus.call_sync(BUS_NAME, path, TRANSACTION, "SetHints", GLib.Variant("(as)", (hints(),)), None,
                               Gio.DBusCallFlags.NONE, 30000, None)
            self.bus.call_sync(BUS_NAME, path, TRANSACTION, method, GLib.Variant(signature, args), None,
                               Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 30000, None)
            stop = GLib.timeout_add_seconds(3 * 3600, loop.quit)       # (PackageKit gone without a word)
            loop.run()
            GLib.source_remove(stop)
        finally:
            self.bus.signal_unsubscribe(sub)
        return out["exit"], out["error"], out["packages"]


def arch() -> str:
    import subprocess
    try:
        return subprocess.run(["dpkg", "--print-architecture"], capture_output=True, text=True, timeout=10).stdout.strip() or "amd64"
    except (OSError, subprocess.SubprocessError):
        return "amd64"


def why(exit_code: int, error: str) -> str:
    if exit_code == EXIT_CANCELLED or "uthenticat" in error or "authoriz" in error:
        return "The password wasn't given, so nothing was changed."
    return error.strip().rstrip(".") + "." if error.strip() else f"PackageKit stopped (exit {exit_code})."


def main(argv, pk=None, say=print, machine=None) -> int:
    args = list(argv[1:])
    verb = args.pop(0) if args else ""
    refresh = "--refresh" in args
    names = [a for a in args if a != "--refresh"]
    if verb not in ("refresh", "install", "remove") or (verb != "refresh" and not names):
        say("usage: huginn_pk.py refresh | install [--refresh] PACKAGE… | remove PACKAGE…")
        return 2
    bad = [n for n in names if not PACKAGE.fullmatch(n)]
    if bad:
        say(f"Not a package name: {bad[0]}")
        return 2
    try:
        pk = pk or PackageKit()
        if verb == "refresh" or refresh:
            say("Fetching the list of Ubuntu's packages")
            code, err, _ = pk.transaction("RefreshCache", (False,), "(b)", say)
            if code != EXIT_SUCCESS:
                say(f"Couldn't fetch the list of Ubuntu's packages ({why(code, err).rstrip('.')}). Is the computer online?")
                return 1
            if verb == "refresh":
                return 0
        if verb == "install":
            code, err, found = pk.transaction("Resolve", (FILTER_NONE, names), "(tas)", say)
            if code != EXIT_SUCCESS:
                say(why(code, err))
                return 1
            ids, have, missing = pick(found, names, machine or arch())
            if missing:
                say(f"Ubuntu has no package called {', '.join(missing)} (or its list hasn't been fetched).")
                return 1
            if not ids:
                say("Already in.")
                return 0
            say("Putting in " + ", ".join(i.split(";", 1)[0] for i in ids))
            code, err, _ = pk.transaction("InstallPackages", (FLAG_ONLY_TRUSTED, ids), "(tas)", say)
        else:
            code, err, found = pk.transaction("Resolve", (FILTER_INSTALLED, names), "(tas)", say)
            ids = [pid for info, pid in found if info == INFO_INSTALLED and pid.split(";", 1)[0] in names]
            if code != EXIT_SUCCESS or not ids:
                say(why(code, err) if code != EXIT_SUCCESS else "Already gone.")
                return 0 if code == EXIT_SUCCESS else 1
            say("Taking out " + ", ".join(i.split(";", 1)[0] for i in ids))
            code, err, _ = pk.transaction("RemovePackages", (FLAG_ONLY_TRUSTED, ids, True, False), "(tasbb)", say)
        if code != EXIT_SUCCESS:
            say(why(code, err))
            return 1
        return 0
    except Exception as e:                                             # noqa: BLE001  (no PackageKit, no bus)
        msg = getattr(e, "message", "") or str(e)
        say(f"PackageKit couldn't be reached ({msg.splitlines()[0][:160] if msg else type(e).__name__}).")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
