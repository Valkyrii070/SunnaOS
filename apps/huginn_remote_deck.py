#!/usr/bin/env python3
"""A Steam Deck on the network, for Forge: paired once over SSH, then a game sent to it and run on its screen, with
the game's output, its crashes and Godot's game link (stutters, errors, live changes) coming back to Forge.

Pairing (Forge › Build › Steam Deck…)
    On the Deck, once, in Desktop Mode: Konsole, `passwd` (a password for the deck user, if it has none), then
    `sudo systemctl enable --now sshd`. Forge makes a key of its own (~/.ssh/huginn_deck) and puts it on the Deck with
    ssh-copy-id in Forge's terminal, where you type the Deck's password: Forge never sees it, and nothing asks for it
    again. A Deck you already reach your own way (your SSH settings, Tailscale) can be added as it is ("own").
    Any Linux computer with SSH works the same way (a SteamOS test machine, a second PC); it says what it is.

    Decks are kept in ~/.config/huginn/decks.json: [{name, host, user, port, own, base, model, os, default}].

Running (Build › Run on the Steam Deck, and Forge's budget tests)
    huginn_remote_deck.py run [--deck NAME] [--project ROOT] [--folder DIR] [--proton] [--windowed] [--no-screen]
                              -- COMMAND…
    A Godot project is sent as it is (the files Godot needs, not .git or exports) with the same Godot this computer
    runs it with, and run from there, so a run after a change sends only what changed. --folder sends a build folder
    instead and runs COMMAND inside it (--proton: a Windows .exe, through the newest Proton on the Deck). The game
    goes on the Deck's screen (Desktop Mode: its own session's display), full screen, with SteamDeck=1 set as Steam
    sets it. `--remote-debug tcp://127.0.0.1:PORT` in COMMAND (Forge's game link) is carried back over the same SSH
    connection, so the Running Game panel shows the Deck's own frame times. Stopping the run (or losing the
    connection) stops the game on the Deck. The exit code is the game's.

    While a run is going, ~/.cache/huginn/deck-runs/<project>.json says so: Forge sends a saved file to the Deck
    before it tells the game to load it again (push()).

Only SSH and tar are used on the Deck (both are part of SteamOS), and only under the Deck's ~/huginn-forge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "decks.json"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn"
RUNS = CACHE / "deck-runs"
KEY = Path.home() / ".ssh" / "huginn_deck"
KEY_COMMENT = "Sunna Forge"
BASE = "~/huginn-forge"
MODELS = {"Jupiter": "Steam Deck LCD", "Galileo": "Steam Deck OLED"}
SIGNALS = {4: "an illegal instruction", 6: "an abort", 7: "a bus error", 8: "a floating-point error", 9: "being killed", 11: "a segmentation fault",
           15: "being told to stop"}
# what a Godot project doesn't need on the Deck (the editor's own state, Git, exports and builds)
SKIP_DIRS = {".git", ".svn", ".hg", ".vs", ".vscode", ".idea", "node_modules", "__pycache__", ".venv", "venv", ".import"}
SKIP_GODOT = {".godot/editor", ".godot/shader_cache", ".godot/mono/temp/obj"}
LIMIT_FILES = 60000


class DeckError(RuntimeError):
    """Something that stops a run, said plainly."""


# ------------------------------------------------------------------------------------------- the Decks known here
def load(path: Path = None) -> list:
    try:
        data = json.loads((path or CONFIG).read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and d.get("host")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(decks: list, path: Path = None) -> None:
    import huginn_store
    huginn_store.write_json(path or CONFIG, decks, mode=None, indent=1)


def find(name: str = "", decks: list = None) -> dict | None:
    decks = load() if decks is None else decks
    if name:
        return next((d for d in decks if d.get("name") == name), None) or next((d for d in decks if d.get("host") == name), None)
    return next((d for d in decks if d.get("default")), None) or (decks[0] if decks else None)


def entry(host: str, user: str = "deck", port: int = 22, own: bool = False, name: str = "", **more) -> dict:
    return {"name": name or host.split(".")[0], "host": host, "user": user or "deck", "port": int(port or 22), "own": bool(own), "base": BASE, **more}


def remember(deck: dict, path: Path = None) -> list:
    """Add a Deck (or update the one with that name or address); the first one is the default."""
    decks = [d for d in load(path) if d.get("name") != deck["name"] and d.get("host") != deck["host"]]
    deck = dict(deck, default=deck.get("default") or not any(d.get("default") for d in decks))
    decks.append(deck)
    save(decks, path)
    return decks


def forget(name: str, path: Path = None) -> list:
    decks = [d for d in load(path) if d.get("name") != name]
    if decks and not any(d.get("default") for d in decks):
        decks[0]["default"] = True
    save(decks, path)
    return decks


def make_default(name: str, path: Path = None) -> list:
    decks = load(path)
    for d in decks:
        d["default"] = d.get("name") == name
    save(decks, path)
    return decks


# ------------------------------------------------------------------------------------------- SSH
def keypair(key: Path = KEY) -> Path:
    """Forge's own key for its Decks (made once, no passphrase: it opens nothing but the Decks it's put on)."""
    if not key.is_file():
        key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", KEY_COMMENT, "-f", str(key)], capture_output=True, text=True, timeout=30)
        if r.returncode or not key.is_file():
            raise DeckError("Couldn't make a key for the Deck: " + (r.stderr.strip() or "ssh-keygen failed"))
    try:                                                  # ssh refuses a private key others can read (a restored backup)
        if key.stat().st_mode & 0o077:
            os.chmod(key, 0o600)
        pub = key.with_name(key.name + ".pub")
        if not pub.is_file():                             # (the half ssh-copy-id sends, made again from the key)
            r = subprocess.run(["ssh-keygen", "-y", "-f", str(key)], capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and r.stdout.startswith("ssh-"):
                pub.write_text(r.stdout.strip() + f" {KEY_COMMENT}\n")
    except OSError:
        pass
    return key


def copy_id_command(host: str, user: str = "deck", port: int = 22, key: Path = KEY) -> str:
    """What Forge types in its terminal to put its key on the Deck (you type the Deck's password there)."""
    return shlex.join(["ssh-copy-id", "-i", str(key) + ".pub", "-p", str(int(port)), "-o", "StrictHostKeyChecking=accept-new", f"{user}@{host}"])


def reachable(host: str, port: int = 22, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def control_dir() -> Path:
    d = CACHE / "deck-ssh"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def ssh_base(deck: dict, master: bool = True) -> list:
    """ssh with the Deck's address, Forge's key (unless it's reached your own way), no questions (a run can't type a
    password), and one connection shared by everything Forge does with it for a couple of minutes."""
    argv = ["ssh", "-p", str(int(deck.get("port") or 22)), "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3", "-o", "LogLevel=ERROR"]
    if not deck.get("own"):
        argv += ["-i", str(deck.get("key") or KEY), "-o", "IdentitiesOnly=yes"]
    if master:
        argv += ["-o", "ControlMaster=auto", "-o", f"ControlPath={control_dir()}/%C", "-o", "ControlPersist=120"]
    for opt in deck.get("options") or []:              # (where the Deck's known key is kept, and how it's checked: nothing that runs a program)
        name = str(opt).split("=", 1)[0].strip().lower()
        if name in ("userknownhostsfile", "stricthostkeychecking", "hostkeyalias", "globalknownhostsfile"):
            argv += ["-o", str(opt)]
    return argv + [f"{deck.get('user') or 'deck'}@{deck['host']}"]


def ssh(deck: dict, command: str, timeout: float = 60, data: bytes = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(ssh_base(deck) + [command], input=data, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise DeckError(f"{deck.get('name') or deck['host']} took too long to answer.") from None
    except FileNotFoundError:
        raise DeckError("ssh isn't installed (openssh-client).") from None


def plain_why(stderr: str, deck: dict) -> str:
    """ssh's complaint, as something to do about it."""
    who = deck.get("name") or deck["host"]
    s = stderr.lower()
    if "could not resolve" in s or "name or service not known" in s:
        return f"{deck['host']} isn't found on the network. Is the Deck on and on the same network? Its IP address (Settings › Internet on the Deck) works too."
    if "connection refused" in s:
        return f"{who} is there but SSH isn't on. On the Deck, in Desktop Mode, in Konsole: sudo systemctl enable --now sshd"
    if "timed out" in s or "no route to host" in s or "network is unreachable" in s:
        return f"Can't reach {who}. Is it awake and on the same network?"
    if "permission denied" in s:
        return (f"{who} didn't accept Forge's key. Pair it again (Build › Steam Deck…)." if not deck.get("own")
                else f"{who} didn't let you in with your own SSH settings. Check you can run: ssh {deck.get('user')}@{deck['host']}")
    if "host key verification failed" in s or "remote host identification has changed" in s:
        return f"{who}'s identity has changed since it was paired (a reinstalled SteamOS?). If that's expected, remove its old entry: ssh-keygen -R {deck['host']}"
    return stderr.strip().splitlines()[-1] if stderr.strip() else f"Couldn't talk to {who}."


PROBE = r"""
. /etc/os-release 2>/dev/null
printf 'os=%s|%s|%s\n' "$ID" "$VERSION_ID" "$PRETTY_NAME"
printf 'board=%s\n' "$(cat /sys/class/dmi/id/board_name 2>/dev/null)"
printf 'host=%s\n' "$(hostname 2>/dev/null || cat /etc/hostname 2>/dev/null)"
printf 'home=%s\n' "$HOME"
printf 'arch=%s\n' "$(uname -m)"
printf 'free=%s\n' "$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2{print $4}')"
printf 'tar=%s\n' "$(command -v tar)"
mode=none
for name in plasmashell kwin_x11 kwin_wayland gnome-shell gamescope; do
  pid=$(pgrep -u "$(id -u)" -x "$name" 2>/dev/null | head -n 1)
  [ -n "$pid" ] || continue
  if [ "$name" = gamescope ]; then mode=game; else mode=desktop; fi
  tr '\0' '\n' < /proc/$pid/environ 2>/dev/null | grep -E '^(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|XDG_RUNTIME_DIR|DBUS_SESSION_BUS_ADDRESS|XDG_SESSION_TYPE)=' | sed 's/^/env=/'
  break
done
printf 'mode=%s\n' "$mode"
"""


def read_probe(text: str) -> dict:
    out = {"env": {}}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key == "env":
            k, _, v = value.partition("=")
            if k:
                out["env"][k] = v
        elif key == "os":
            ident, version, pretty = (value.split("|") + ["", "", ""])[:3]
            out.update(osId=ident, osVersion=version, os=pretty or ident)
        elif key in ("board", "host", "home", "arch", "free", "mode", "tar"):
            out[key] = value.strip()
    out["model"] = MODELS.get(out.get("board", ""), "")
    out["steamos"] = out.get("osId") == "steamos"
    try:
        out["freeMb"] = int(out.get("free") or 0) // 1024
    except ValueError:
        out["freeMb"] = 0
    out["what"] = out["model"] or ("a SteamOS computer" if out["steamos"] else (out.get("os") or "a Linux computer"))
    return out


def probe(deck: dict, timeout: float = 25) -> dict:
    """What the Deck is and what it's showing: {ok, why, what, model, os, mode (desktop|game|none), env, home, …}."""
    r = ssh(deck, "sh -s", timeout=timeout, data=PROBE.encode())
    if r.returncode:
        return {"ok": False, "why": plain_why(r.stderr.decode(errors="replace"), deck)}
    info = read_probe(r.stdout.decode(errors="replace"))
    return dict(info, ok=bool(info.get("home")), why="" if info.get("home") else "The Deck answered, but not as expected.")


# ------------------------------------------------------------------------------------------- what's sent
def slug(root: Path) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "game"
    return f"{name[:40]}-{hashlib.sha1(str(root.resolve()).encode()).hexdigest()[:6]}"


def remote_path(deck: dict, home: str, *parts: str) -> str:
    base = str(deck.get("base") or BASE)
    if base.startswith("~/"):
        base = home.rstrip("/") + base[1:]
    elif base == "~":
        base = home
    return "/".join([base.rstrip("/")] + [p.strip("/") for p in parts if p])


def export_dirs(root: Path) -> set:
    """The folders a Godot project's exports go into (export_presets.cfg), relative to it: not needed to run it."""
    try:
        text = (Path(root) / "export_presets.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    out = set()
    for m in re.finditer(r'^export_path\s*=\s*"([^"]+)"', text, re.M):
        parent = os.path.dirname(m.group(1).removeprefix("res://"))
        if parent and not parent.startswith(("/", "..")):
            out.add(os.path.normpath(parent).replace(os.sep, "/"))
    return out


def project_files(root: Path, godot: bool = True) -> list:
    """[(relative path, size, mtime, executable)] of what a run needs, without what only the editor or Git needs: for
    a Godot project also not the folders Godot itself ignores (.gdignore) or exports into."""
    out, root = [], Path(root)
    skip = (SKIP_GODOT | export_dirs(root)) if godot else set()
    for here, dirs, files in os.walk(root):
        rel_here = os.path.relpath(here, root)
        rel_here = "" if rel_here == "." else rel_here.replace(os.sep, "/")
        keep = []
        for d in sorted(dirs):
            r = f"{rel_here}/{d}" if rel_here else d
            if d in SKIP_DIRS or r in skip or (d.startswith(".") and d != ".godot") or (godot and r != ".godot" and os.path.exists(os.path.join(here, d, ".gdignore"))):
                continue
            keep.append(d)
        dirs[:] = keep
        for f in sorted(files):
            r = f"{rel_here}/{f}" if rel_here else f
            if f.startswith(".huginn") or f.endswith((".tmp", ".swp", "~")):
                continue
            full = os.path.join(here, f)
            try:
                st = os.stat(full)
                if os.path.islink(full) and not (os.path.realpath(full) + os.sep).startswith(os.path.realpath(root) + os.sep):
                    continue                                  # a link out of the project (to your keys, say) isn't sent
            except OSError:
                continue
            if not os.path.isfile(full):
                continue
            out.append((r, st.st_size, int(st.st_mtime), bool(st.st_mode & 0o111)))
            if len(out) > LIMIT_FILES:
                raise DeckError(f"{root.name} has more than {LIMIT_FILES} files to send; that's more than a game needs. Is a build or a library inside it?")
    return out


def remote_files(deck: dict, folder: str) -> dict:
    """{relative path: (size, mtime)} of what's in the Deck's copy already."""
    r = ssh(deck, f"cd {shlex.quote(folder)} 2>/dev/null && find . -type f -printf '%P\\t%s\\t%T@\\n'", timeout=120)
    out = {}
    for line in r.stdout.decode(errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            try:
                out[parts[0]] = (int(parts[1]), int(float(parts[2])))
            except ValueError:
                continue
    return out


def human(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


SEND_STALL = 60                                           # seconds a transfer to the Deck may go without moving


def send(deck: dict, root: Path, folder: str, files: list, say=print, renames: dict = None) -> int:
    """Send these files ([(rel, size, mtime, exec)]) into the Deck's folder as one tar stream; mtimes are kept, so the
    next sync knows they're there. renames maps a rel path to the name it gets there. Returns the bytes sent."""
    if not files:
        return 0
    total, done, told = sum(f[1] for f in files), 0, [0.0]
    proc = subprocess.Popen(ssh_base(deck) + [f"mkdir -p {shlex.quote(folder)} && tar --no-same-owner -xf - -C {shlex.quote(folder)}"],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    err = []
    t = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
    t.start()
    started = time.monotonic()
    moved, stalled = [time.monotonic()], []

    def watch():                                              # a transfer that stops moving (the Deck asleep, the network gone) is ended
        while proc.poll() is None:
            if time.monotonic() - moved[0] > SEND_STALL:
                stalled.append(True)
                proc.kill()
                return
            time.sleep(1)
    threading.Thread(target=watch, daemon=True).start()
    try:
        with tarfile.open(fileobj=proc.stdin, mode="w|", format=tarfile.GNU_FORMAT) as tar:
            for rel, size, mtime, execu in files:
                src = Path(root) / rel
                info = tarfile.TarInfo((renames or {}).get(rel, rel))
                info.size, info.mtime, info.mode = size, mtime, 0o755 if execu else 0o644
                with open(src, "rb") as fh:
                    tar.addfile(info, fh)
                done += size
                moved[0] = time.monotonic()
                if total > 8 * 1024 * 1024 and time.monotonic() - told[0] > 2:
                    told[0] = time.monotonic()
                    say(f"  {done * 100 // max(1, total)}%  ({human(done)} of {human(total)})")
        proc.stdin.close()
    except (BrokenPipeError, OSError) as e:
        proc.kill()
        proc.wait()
        t.join(2)
        if stalled:
            raise DeckError(f"Sending to {deck.get('name') or deck['host']} stopped moving for {SEND_STALL} seconds, so it was ended. Is the Deck awake and on the network?") from None
        raise DeckError(plain_why(b"".join(x for x in err if x).decode(errors="replace") or str(e), deck)) from None
    moved[0] = time.monotonic()
    try:
        code = proc.wait(timeout=SEND_STALL)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise DeckError(f"{deck.get('name') or deck['host']} took the files but didn't finish unpacking them.") from None
    t.join(5)
    if stalled:
        raise DeckError(f"Sending to {deck.get('name') or deck['host']} stopped moving for {SEND_STALL} seconds, so it was ended. Is the Deck awake and on the network?")
    if code:
        raise DeckError("Sending to the Deck failed: " + plain_why(b"".join(x for x in err if x).decode(errors="replace"), deck))
    took = time.monotonic() - started
    if total > 8 * 1024 * 1024:
        say(f"  sent {human(total)} in {took:.1f} s")
    return total


def sync(deck: dict, root: Path, folder: str, files: list, say=print) -> dict:
    """Make the Deck's folder hold these files and nothing else: only what's new or changed is sent (by size and
    time), and what's gone here goes there too. {sent, bytes, removed, kept}."""
    there = remote_files(deck, folder)
    wanted = {f[0] for f in files}
    changed = [f for f in files if there.get(f[0]) != (f[1], f[2])]
    gone = sorted(p for p in there if p not in wanted)
    if changed:
        say(f"Sending {len(changed)} {'file' if len(changed) == 1 else 'files'} ({human(sum(f[1] for f in changed))}) to {deck.get('name') or deck['host']}…")
    sent = send(deck, root, folder, changed, say)
    if gone:
        listed = "\0".join(gone).encode() + b"\0"
        r = ssh(deck, f"cd {shlex.quote(folder)} && xargs -0 rm -f --", data=listed, timeout=120)
        if r.returncode:
            say("  (couldn't remove what was deleted here: " + plain_why(r.stderr.decode(errors="replace"), deck) + ")")
    return {"sent": len(changed), "bytes": sent, "removed": len(gone), "kept": len(files) - len(changed)}


def push(deck: dict, root: Path, rels: list, folder: str) -> bool:
    """Send a few files (a save while the game runs there), quickly over the run's own connection."""
    files = []
    for rel in rels:
        try:
            st = os.stat(Path(root) / rel)
        except OSError:
            continue
        files.append((rel, st.st_size, int(st.st_mtime), bool(st.st_mode & 0o111)))
    try:
        send(deck, root, folder, files, lambda _s: None)
        return True
    except DeckError:
        return False


# ------------------------------------------------------------------------------------------- Godot itself
def elf_x86_64(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(20)
        return head[:4] == b"\x7fELF" and head[4] == 2 and int.from_bytes(head[18:20], "little") == 0x3E
    except OSError:
        return False


def godot_binary(argv0: str) -> Path:
    """The Godot program to send (the very one this computer runs the project with)."""
    if argv0 == "flatpak":
        raise DeckError("This project runs with Godot from Flathub, which can't be sent to the Deck. Add the same Godot version with Godot Versions "
                        "(Valhalla › Godot), and Forge sends that.")
    found = shutil.which(argv0) or argv0
    path = Path(os.path.realpath(found))
    if not path.is_file():
        raise DeckError(f"Godot ({argv0}) isn't found here.")
    if not elf_x86_64(path):
        raise DeckError(f"{path.name} isn't a Linux x86-64 program, so it can't run on the Deck.")
    return path


def file_hash(path: Path) -> str:
    """A short hash of a file, kept in the cache by size and time (Godot is 100 MB or more: hashing it each run is slow)."""
    st = path.stat()
    memo = CACHE / "deck-hashes.json"
    try:
        known = json.loads(memo.read_text())
    except (OSError, ValueError):
        known = {}
    key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    if key in known:
        return known[key]
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    known = {k: v for k, v in known.items() if not k.startswith(f"{path}|")}
    known[key] = h.hexdigest()[:16]
    try:
        memo.parent.mkdir(parents=True, exist_ok=True)
        memo.write_text(json.dumps(known))
    except OSError:
        pass
    return known[key]


def ensure_godot(deck: dict, home: str, path: Path, say=print) -> str:
    """Godot on the Deck (sent once for each version): its path there."""
    tag = file_hash(path)
    folder = remote_path(deck, home, "godot", tag)
    there = remote_files(deck, folder)
    st = path.stat()
    if there.get("godot") != (st.st_size, int(st.st_mtime)):
        say(f"Sending Godot ({path.name}, {human(st.st_size)}) to {deck.get('name') or deck['host']}, once…")
        send(deck, path.parent, folder, [(path.name, st.st_size, int(st.st_mtime), True)], say, renames={path.name: "godot"})
    return folder + "/godot"


# ------------------------------------------------------------------------------------------- the run
WRAPPER = r"""
exec 3<&0
"$@" </dev/null &
pid=$!
mkdir -p "$(dirname "$HUGINN_RUN_FILE")" 2>/dev/null
echo "$pid" > "$HUGINN_RUN_FILE"
( cat <&3 >/dev/null; kill -TERM "$pid" 2>/dev/null; sleep 3; kill -KILL "$pid" 2>/dev/null ) &
watcher=$!
wait "$pid"
code=$?
kill "$watcher" 2>/dev/null
rm -f "$HUGINN_RUN_FILE"
exit "$code"
"""


def is_godot_run(argv: list) -> bool:
    return bool(argv) and "--path" in argv and argv[0] != "flatpak"


def plan_godot(argv: list, root: Path) -> tuple:
    """A local Godot run's arguments as they'll be on the Deck: (godot binary here, args there, link port here)."""
    godot = godot_binary(argv[0])
    args, link, i = [], 0, 1
    while i < len(argv):
        a = argv[i]
        if a == "--path" and i + 1 < len(argv):
            args += ["--path", "."]
            i += 2
            continue
        if a == "--remote-debug" and i + 1 < len(argv):
            m = re.match(r"tcp://(127\.0\.0\.1|localhost):(\d+)$", argv[i + 1])
            if m:
                link = int(m.group(2))
                i += 2
                continue
        args.append(a)
        i += 1
    return godot, args, link


def run_file(root: Path) -> Path:
    return RUNS / (slug(root) + ".json")


def active_run(root) -> dict | None:
    """The run on a Deck going on now for this project (its Deck and folder there), if any."""
    if not root:
        return None
    try:
        run = json.loads(run_file(Path(root)).read_text())
        pid = int(run["pid"])
        os.kill(pid, 0)
        # the process with that number has to be the one that wrote it (a number used again by something else after a
        # crash isn't a run): it started before the file was written
        with open(f"/proc/{pid}/stat", "rb") as f:
            ticks = int(f.read().rsplit(b")", 1)[1].split()[19])
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        began = time.time() - up + ticks / os.sysconf("SC_CLK_TCK")
        if began > float(run.get("started", 0)) + 2:
            return None
        return run
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def newest_proton(paths: list) -> str:
    """The newest Proton of these folders: by its version as a number (Proton 10 is newer than Proton 9), a numbered
    one before Experimental (which can be anything), and Experimental when it's all there is."""
    def version(p: str):
        m = re.search(r"Proton[ -]?(\d+(?:\.\d+)*)", p.rsplit("/", 1)[-1])
        return tuple(int(x) for x in m.group(1).split(".")) if m else ()
    numbered = [p for p in paths if version(p)]
    if numbered:
        return max(numbered, key=version)
    return next((p for p in paths if "Experimental" in p), paths[0] if paths else "")


def describe_exit(code: int) -> str:
    if code > 128 and code - 128 in SIGNALS:
        return f"The game stopped on the Deck because of {SIGNALS[code - 128]} (signal {code - 128})."
    if code == 255:
        return "The connection to the Deck was lost."
    return f"The game ended on the Deck (exit code {code})." if code else "The game ended on the Deck."


FREE_PORT = "python3 -c 'import socket; s = socket.socket(); s.bind((\"127.0.0.1\", 0)); print(s.getsockname()[1])' 2>/dev/null"


def free_port(deck: dict) -> int:
    """A port nobody uses on the Deck, for the game link to come back through (else one picked at random)."""
    r = ssh(deck, FREE_PORT, timeout=20)
    try:
        return int(r.stdout.decode().strip())
    except ValueError:
        return random.randint(41000, 48999)


def start(deck: dict, folder: str, argv_there: list, env: dict, link: int, run_marker: str) -> subprocess.Popen:
    """ssh into the Deck and start the game there (in its folder, with its environment, the game link carried back on
    the same connection). The game stops when this process's stdin closes (or the connection goes)."""
    env_words = [f"{k}={v}" for k, v in sorted(env.items())] + [f"HUGINN_RUN_FILE={run_marker}"]
    rport = free_port(deck) if link else 0
    args = [a.replace("tcp://127.0.0.1:@LINK@", f"tcp://127.0.0.1:{rport}") for a in argv_there]
    remote = (f"cd {shlex.quote(folder)} && exec env {' '.join(shlex.quote(w) for w in env_words)} sh -c {shlex.quote(WRAPPER)} huginn-forge "
              + " ".join(shlex.quote(a) for a in args))
    cmd = ssh_base(deck, master=False)
    if link:
        cmd[1:1] = ["-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{rport}:127.0.0.1:{link}"]
    return subprocess.Popen(cmd + [remote], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)


def prepare(deck: dict, root: Path, argv: list, folder_rel: str = "", proton: bool = False, windowed: bool = False, no_screen: bool = False,
            say=print) -> dict:
    """Everything before the game starts: what the Deck is and shows, what's sent (only what changed), and the command
    there. {folder, argv, env, link, marker, build, who}."""
    root = Path(root).resolve()
    who = deck.get("name") or deck["host"]
    say(f"Steam Deck: {who} ({deck.get('user') or 'deck'}@{deck['host']})")
    info = probe(deck)
    if not info["ok"]:
        raise DeckError(info["why"])
    if info.get("arch") and info["arch"] != "x86_64":
        raise DeckError(f"{who} is {info['arch']}, not x86-64: this game can't run there.")
    if not info.get("tar"):
        raise DeckError(f"{who} has no tar, which sending needs.")
    if not no_screen and info.get("mode") == "game":
        raise DeckError(f"{who} is in Game Mode. Switch it to Desktop Mode (Steam button › Power › Switch to Desktop), then run again: "
                        "Forge puts the game on the desktop's screen.")
    if not no_screen and info.get("mode") != "desktop":
        raise DeckError(f"Nobody's signed in on {who}'s screen. Turn it on and switch to Desktop Mode, then run again.")
    say(f"  {info['what']}" + (f", {info['os']}" if info.get("os") and info["what"] != info["os"] else "") + (", Desktop Mode" if info.get("mode") == "desktop" else ""))
    home, env = info["home"], {}
    if not no_screen:
        env.update({k: v for k, v in info["env"].items() if k in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")})
    env["SteamDeck"] = "1"
    here = slug(root)
    link = 0
    if folder_rel:                                        # a build: its folder, and the command inside it
        local = (root / folder_rel).resolve()
        if not local.is_dir():
            raise DeckError(f"{folder_rel} isn't there. Build it first.")
        folder = remote_path(deck, home, here, "builds", re.sub(r"[^A-Za-z0-9._-]+", "-", local.name))
        files = project_files(local, godot=False)
        need = sum(f[1] for f in files) // (1024 * 1024)
        if info.get("freeMb") and need > info["freeMb"]:
            raise DeckError(f"{local.name} needs {need} MB and {who} has {info['freeMb']} MB free.")
        sync(deck, local, folder, files, say)
        argv_there = list(argv)
        if proton:
            found = ssh(deck, "ls -d \"$HOME\"/.steam/steam/steamapps/common/Proton* \"$HOME\"/.local/share/Steam/steamapps/common/Proton* 2>/dev/null")
            tools = [p for p in found.stdout.decode(errors="replace").split("\n") if p.strip()]
            pick = newest_proton(tools)
            if not pick:
                raise DeckError(f"{who} has no Proton yet. Run any Windows game there once from Steam (it installs Proton), then try again.")
            say(f"  through {pick.rsplit('/', 1)[-1]}")
            argv_there = [pick + "/proton", "run"] + argv_there
            env.update({"STEAM_COMPAT_DATA_PATH": remote_path(deck, home, here, "proton-prefix"), "STEAM_COMPAT_CLIENT_INSTALL_PATH": home + "/.steam/steam"})
            ssh(deck, "mkdir -p " + shlex.quote(env["STEAM_COMPAT_DATA_PATH"]))
        elif argv_there and not argv_there[0].startswith(("/", "./")) and (local / argv_there[0]).is_file():
            argv_there[0] = "./" + argv_there[0]
    else:                                                 # a Godot project, run from its files with the same Godot
        if not (root / "project.godot").is_file() or not is_godot_run(argv):
            raise DeckError("Run on the Steam Deck sends a Godot project, or a build folder (--folder).")
        if (root / ".godot").is_dir() is False:
            raise DeckError("Run the game here once first (Godot prepares its files then), then run it on the Deck.")
        godot, args, link = plan_godot(argv, root)
        if any(p.suffix == ".csproj" for p in root.glob("*.csproj")):
            raise DeckError("A C# Godot project can't run on the Deck from its files (the Deck has no .NET). Export a Linux build and run that on the Deck.")
        folder = remote_path(deck, home, here, "project")
        files = project_files(root)
        need = sum(f[1] for f in files) // (1024 * 1024)
        if info.get("freeMb") and need > info["freeMb"]:
            raise DeckError(f"The project needs {need} MB and {who} has {info['freeMb']} MB free.")
        exe = ensure_godot(deck, home, godot, say)
        sync(deck, root, folder, files, say)
        if not windowed and not no_screen and "--fullscreen" not in args and "-f" not in args and "--windowed" not in args:
            args.append("--fullscreen")
        argv_there = [exe] + args + (["--remote-debug", "tcp://127.0.0.1:@LINK@"] if link else [])
    return {"folder": folder, "argv": argv_there, "env": env, "link": link, "marker": remote_path(deck, home, ".running", here), "build": bool(folder_rel),
            "who": who, "what": info.get("what", ""), "root": str(root)}


def launch(deck: dict, plan: dict) -> subprocess.Popen:
    """Start what prepare() made ready; the Deck's run file says it's going (for saves sent while it runs). The game
    stops when the Popen's stdin is closed. finish(plan) when it's over."""
    RUNS.mkdir(parents=True, exist_ok=True)
    run_file(Path(plan["root"])).write_text(json.dumps({"deck": deck.get("name"), "host": deck["host"], "root": plan["root"], "folder": plan["folder"],
                                                        "pid": os.getpid(), "started": time.time(), "build": plan["build"]}))
    try:
        return start(deck, plan["folder"], plan["argv"], plan["env"], plan["link"], plan["marker"])
    except BaseException:
        finish(plan)                                      # (it didn't start: no run is going on)
        raise


def finish(plan: dict) -> None:
    try:
        run_file(Path(plan["root"])).unlink()
    except OSError:
        pass


def run(deck: dict, root: Path, argv: list, folder_rel: str = "", proton: bool = False, windowed: bool = False, no_screen: bool = False,
        say=print, out=None) -> int:
    """Send and run (see the top of this file). Returns the game's exit code."""
    out = out or sys.stdout.buffer
    plan = prepare(deck, root, argv, folder_rel, proton, windowed, no_screen, say)
    who, link = plan["who"], plan["link"]
    say(f"Running on {who}" + (" (the game link comes back to Forge)" if link else "") + "…")
    try:
        proc = launch(deck, plan)
        stopping = []

        def stop(*_a):
            stopping.append(1)
            try:
                proc.stdin.close()                        # the Deck's side sees that and stops the game
            except OSError:
                pass
        old = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            while True:
                chunk = proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(4096)
                if not chunk:
                    break
                out.write(chunk)
                out.flush()
            code = proc.wait()
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        if stopping:
            say(f"Stopped the game on {who}.")
            return 0
        if code:
            say(describe_exit(code))
        return code
    finally:
        finish(plan)


# ------------------------------------------------------------------------------------------- the command line
def main(argv: list = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    game = []
    if "--" in argv:
        game, argv = argv[argv.index("--") + 1:], argv[:argv.index("--")]
    p = argparse.ArgumentParser(prog="huginn_remote_deck.py")
    sub = p.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run")
    r.add_argument("--deck", default="")
    r.add_argument("--project", default=".")
    r.add_argument("--folder", default="")
    r.add_argument("--proton", action="store_true")
    r.add_argument("--windowed", action="store_true")
    r.add_argument("--no-screen", action="store_true")
    pr = sub.add_parser("probe")
    pr.add_argument("--deck", default="")
    sub.add_parser("list")
    a = p.parse_args(argv)

    def say(text: str) -> None:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()
    if a.what == "list":
        for d in load():
            say(f"{'*' if d.get('default') else ' '} {d['name']}  {d.get('user')}@{d['host']}:{d.get('port', 22)}  {d.get('model') or d.get('what') or ''}")
        return 0
    deck = find(a.deck)
    if deck is None:
        say("No Steam Deck is paired yet: Build › Steam Deck… in Forge pairs one." if not a.deck else f"No Deck called {a.deck} is paired.")
        return 2
    if a.what == "probe":
        say(json.dumps(probe(deck), indent=1))
        return 0
    try:
        return run(deck, Path(a.project), game, a.folder, a.proton, a.windowed, a.no_screen, say)
    except DeckError as e:
        say(f"error: {e}")
        return 3
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
