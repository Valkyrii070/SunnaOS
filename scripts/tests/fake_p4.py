#!/usr/bin/env python3
"""A stand-in for Perforce's p4 command, for the tests (installed as `p4` in a folder put first on PATH). It keeps
a depot and the workspaces in one JSON file (FAKE_P4) and answers the commands huginn_vcs.py uses the way p4 does:
with -ztag -Mj, one JSON object per line. The old -G format is available for baseline tests. Who's asking
comes from P4USER and P4CLIENT; each client has a root folder on disk. Checked-in files are left read-only, as p4
leaves them; checking one out makes it writable; a file type with +l can be open by one person at a time.

Not Perforce: no server, no streams, no integration, one depot path per workspace path (//depot/<rel>)."""
import difflib
import json
import marshal
import os
import stat
import sys
from pathlib import Path

STATE = Path(os.environ["FAKE_P4"])
USER, CLIENT = os.environ.get("P4USER", "astrid"), os.environ.get("P4CLIENT", "astrid-ws")


def load():
    return json.loads(STATE.read_text())


def save(st):
    STATE.write_text(json.dumps(st, indent=1))


def emit(rec):
    if sys.argv[1:2] == ["-G"]:
        sys.stdout.buffer.write(marshal.dumps({k.encode(): (v if isinstance(v, bytes) else str(v).encode()) for k, v in rec.items()}))
    else:
        fields = {k: str(v) for k, v in rec.items() if k != "code"}
        for key in ("severity", "generic", "level"):
            if key in fields:
                fields[key] = int(fields[key])
        print(json.dumps(fields))


def error(msg):
    emit({"code": "error", "data": msg + "\n", "severity": "3", "generic": "17"})


def ws(st):
    return st["clients"][CLIENT]


def local(st, depot):
    return str(Path(ws(st)["root"]) / depot[len("//depot/"):])


def depot_of(st, path):
    root = Path(ws(st)["root"]).resolve()
    rel = Path(path).resolve().relative_to(root)
    return "//depot/" + str(rel)


def readonly(path, ro=True):
    p = Path(path)
    if p.exists():
        mode = p.stat().st_mode
        p.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) if ro else mode | stat.S_IWUSR)


def matches(st, arg):
    """The depot paths (in the depot, or opened for add) an argument names: a file, <dir>/... or <dir>/*."""
    known = sorted(set(st["depot"]) | {d for c in st["clients"].values() for d in c["opened"]})
    try:
        if arg.endswith("/..."):
            base = depot_of(st, arg[:-4]).rstrip("/") + "/"
            return [d for d in known if d.startswith(base) or base == "//depot/./"]
        if arg.endswith("/*"):
            base = depot_of(st, arg[:-2]).rstrip("/")
            return [d for d in known if d.rsplit("/", 1)[0] == base]
        return [depot_of(st, arg)]
    except ValueError:
        return []


def fstat_rec(st, d):
    me = ws(st)
    rec = {"code": "stat", "depotFile": d, "clientFile": local(st, d), "isMapped": ""}
    f = st["depot"].get(d)
    if f:
        rec.update(headAction=f.get("action", "add"), headType=f["type"], headRev=f["rev"], haveRev=me["have"].get(d, 0))
    o = me["opened"].get(d)
    if o:
        rec.update(action=o["action"], change=o.get("change", "default"), type=(f or {}).get("type", "text"), actionOwner=USER)
        if o.get("locked"):
            rec["ourLock"] = ""
    n = 0
    for name, c in st["clients"].items():
        if name != CLIENT and d in c["opened"]:
            rec[f"otherOpen{n}"] = f"{c['user']}@{name}"
            rec[f"otherAction{n}"] = c["opened"][d]["action"]
            if c["opened"][d].get("locked"):
                rec["otherLock"] = ""
                rec["otherLock0"] = f"{c['user']}@{name}"
            n += 1
    if n:
        rec["otherOpen"] = n
    return rec


def main(argv):
    args = argv[2:] if argv[:2] == ["-ztag", "-Mj"] else argv[1:] if argv[:1] == ["-G"] else argv
    st = load()
    cmd, rest = args[0], args[1:]
    me = ws(st)
    with open(STATE.with_suffix(".log"), "a") as f:
        f.write(json.dumps([USER] + args) + "\n")
    if cmd == "info":
        emit({"code": "stat", "userName": USER, "clientName": CLIENT, "clientRoot": me["root"], "clientStream": "//studio/main",
              "serverAddress": "ssl:perforce.example.test:1666", "serverVersion": "P4D/LINUX26X86_64/2025.1 (stand-in)"})
        return 0
    if cmd == "fstat":
        opened_only = "-Ro" in rest
        paths = [a for a in rest if not a.startswith("-") and a not in ("clientFile,depotFile",)]
        i = 0
        while i < len(rest):
            if rest[i] == "-T":
                paths = [a for a in paths if a != rest[i + 1]]
            i += 1
        found = 0
        for arg in paths:
            for d in matches(st, arg):
                if d not in st["depot"] and d not in me["opened"]:
                    continue
                if opened_only and d not in me["opened"]:
                    continue
                emit(fstat_rec(st, d))
                found += 1
        if not found:
            error(f"{paths[0] if paths else '//...'} - " + ("file(s) not opened on this client." if opened_only else "no such file(s)."))
        return 0
    if cmd in ("edit", "add", "delete", "lock", "unlock", "revert"):
        unchanged_only = "-a" in rest
        for arg in [a for a in rest if not a.startswith("-")]:
            for d in matches(st, arg):
                path = local(st, d)
                if cmd == "edit":
                    if d not in st["depot"]:
                        error(f"{path} - file(s) not on client.")
                        continue
                    if "+l" in st["depot"][d]["type"]:
                        other = next((f"{c['user']}@{n}" for n, c in st["clients"].items() if n != CLIENT and d in c["opened"]), "")
                        if other:
                            error(f"{d} - can't edit exclusive file already opened")
                            continue
                    me["opened"][d] = {"action": "edit", "change": "default"}
                    readonly(path, False)
                    emit({"code": "stat", "depotFile": d, "clientFile": path, "workRev": st["depot"][d]["rev"], "action": "edit", "type": st["depot"][d]["type"]})
                elif cmd == "add":
                    me["opened"][d] = {"action": "add", "change": "default"}
                    emit({"code": "stat", "depotFile": d, "clientFile": path, "workRev": "1", "action": "add", "type": "text"})
                elif cmd == "delete":
                    me["opened"][d] = {"action": "delete", "change": "default"}
                    Path(path).unlink(missing_ok=True)
                    emit({"code": "stat", "depotFile": d, "clientFile": path, "action": "delete"})
                elif cmd in ("lock", "unlock"):
                    if d not in me["opened"]:
                        error(f"{d} - file(s) not opened on this client.")
                        continue
                    if cmd == "lock" and any(c["opened"].get(d, {}).get("locked") for n, c in st["clients"].items() if n != CLIENT):
                        error(f"{d} - already locked by someone else.")
                        continue
                    me["opened"][d]["locked"] = cmd == "lock"
                    emit({"code": "stat", "depotFile": d, "clientFile": path})
                elif cmd == "revert":
                    o = me["opened"].get(d)
                    if not o:
                        error(f"{arg} - file(s) not opened on this client.")
                        continue
                    if unchanged_only and o["action"] == "edit" and Path(path).read_text() != st["depot"][d]["content"]:
                        continue
                    if o["action"] in ("edit", "delete"):
                        Path(path).write_text(st["depot"][d]["content"])
                        readonly(path)
                    del me["opened"][d]
                    emit({"code": "stat", "depotFile": d, "clientFile": path, "oldAction": o["action"]})
        save(st)
        return 0
    if cmd == "sync":
        n = 0
        for d, f in sorted(st["depot"].items()):
            if me["have"].get(d, 0) < f["rev"] and d not in me["opened"]:
                path = local(st, d)
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                readonly(path, False)
                if f.get("action") == "delete":
                    Path(path).unlink(missing_ok=True)
                else:
                    Path(path).write_text(f["content"])
                    readonly(path)
                me["have"][d] = f["rev"]
                emit({"code": "stat", "depotFile": d, "clientFile": path, "rev": f["rev"], "action": "updated"})
                n += 1
        if not n:
            error("//... - file(s) up-to-date.")
        save(st)
        return 0
    if cmd == "submit":
        mine = {d: o for d, o in me["opened"].items() if o.get("change", "default") == ("default" if "-d" in rest else rest[rest.index("-c") + 1])}
        if not mine:
            error("No files to submit.")
            return 0
        st["change"] = st.get("change", 100) + 1
        for d, o in mine.items():
            path = local(st, d)
            f = st["depot"].setdefault(d, {"rev": 0, "type": "text", "content": ""})
            f["rev"] += 1
            f["action"] = "delete" if o["action"] == "delete" else o["action"]
            if o["action"] != "delete":
                f["content"] = Path(path).read_text()
                readonly(path)
            me["have"][d] = f["rev"]
            del me["opened"][d]
        emit({"code": "stat", "change": "default", "locked": str(len(mine))})
        emit({"code": "stat", "submittedChange": str(st["change"])})
        save(st)
        return 0
    if cmd == "changes":
        for n, c in st.get("pending", {}).items():
            if c["client"] == CLIENT:
                emit({"code": "stat", "change": n, "desc": c["desc"], "status": "pending", "client": CLIENT, "user": USER})
        return 0
    if cmd == "reconcile":
        preview = "-n" in rest
        root = Path(me["root"])
        found = []
        for p in sorted(root.rglob("*")):
            if p.is_file():
                d = depot_of(st, p)
                if d in me["opened"]:
                    continue
                f = st["depot"].get(d)
                if f is None:
                    found.append((d, "add"))
                elif f.get("action") != "delete" and me["have"].get(d, 0) == f["rev"] and p.read_text() != f["content"]:
                    found.append((d, "edit"))           # (as Perforce: against the revision you have; only the head's text is kept here)
        for d, f in st["depot"].items():
            if f.get("action") != "delete" and d not in me["opened"] and not Path(local(st, d)).exists():
                found.append((d, "delete"))
        if not found:
            error("//... - no file(s) to reconcile.")
            return 0
        for d, action in found:
            if not preview:
                me["opened"][d] = {"action": action, "change": "default"}
            emit({"code": "stat", "depotFile": d, "clientFile": local(st, d), "action": action})
        save(st)
        return 0
    if cmd == "diff":
        path = rest[-1]
        d = depot_of(st, path)
        old = st["depot"].get(d, {}).get("content", "")
        new = Path(path).read_text() if Path(path).exists() else ""
        sys.stdout.write(f"--- {d}\n+++ {path}\n" + "".join(l if l.endswith("\n") else l + "\n" for l in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=3) if not l.startswith(("---", "+++"))))
        return 0
    error(f"Unknown command.  Try 'p4 help' for info. ({cmd})")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
