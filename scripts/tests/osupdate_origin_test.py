#!/usr/bin/env python3
"""An update can't change where a computer gets its updates (audit F08), but for the one planned move from huginn-os to
stable. Made-up systems in a temp folder; nothing touches the real system or the network.
Usage: osupdate_origin_test.py <kit root>"""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = Path(tempfile.mkdtemp(prefix="osupdate-origin-"))
os.environ["HOME"] = str(home)
sys.path[:0] = [str(KIT / "apps")]
import huginn_osupdate as up

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond: passed += 1
    else:
        failed += 1
        print("FAIL", what, extra)

OLD, NEW, DATE = "1" * 40, "2" * 40, "2026-12-11"
MINE, SUNNA = "astrid/SunnaOS", "Valkyrii070/SunnaOS"
def conf(repo=MINE, branch="huginn-os"):
    return f"repo: https://github.com/{repo}.git\nbranch: {branch}\n"
made = 0
def system(asks: str, repo=MINE, branch="huginn-os", updater=None):
    """A made-up system following repo/branch, with a fetched version waiting whose config/update.conf says `asks`."""
    global made
    made += 1
    root = home / f"system{made}"
    kit = up.state_dir(root) / "staged/kit"
    for rel in up.NEEDED:
        path = kit / rel
        if path.suffix or path.name == "huginn-session":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}" if path.suffix == ".json" else "VERSION = 2\n")
        else:
            path.mkdir(parents=True)
    (kit / "config/update.conf").write_text(asks)
    if updater is not None:
        (kit / "apps/huginn_osupdate.py").write_text(updater)
        shutil.copy(KIT / "apps/huginn_store.py", kit / "apps/huginn_store.py")
    up.write_source(root, repo, branch, OLD, "2026-12-01")
    up.save_state(root, staged={"sha": NEW, "date": DATE, "title": "Test", "news": [], "kit": str(kit)})
    return root
def followed(root):
    have = up.source(root)
    return have["repo"], have["branch"], have["commit"]
def get(url, *_a):                                                 # GitHub: the version in place is the newest
    return json.dumps({"sha": NEW, "commit": {"committer": {"date": DATE}, "message": "Test"}}).encode()

# --------------------------------------------------------------------------------------- apply(): what is never followed
for why, asks, named in (
        ("another repository", conf(repo="mallory/SunnaOS"), "mallory/SunnaOS"),
        ("another repository with the allowed branch", conf(repo="mallory/SunnaOS", branch="stable"), "mallory/SunnaOS"),
        ("another site", "repo: https://evil.example/a/b.git\nbranch: huginn-os\n", "evil.example"),
        ("another branch", conf(branch="dev"), "dev"),
        ("a branch that climbs", conf(branch="../../x"), "../../x")):
    root, said = system(asks), []
    done = up.apply(root, log=said.append)
    ok(f"{why}: the update goes in and the computer still follows its own", followed(root) == (MINE, "huginn-os", NEW), followed(root))
    ok(f"{why}: it's logged, and says what was asked for", any("asked to move to" in t and named in t and "wasn't moved" in t for t in said), said)
    ok(f"{why}: Software Update shows it", "wasn't moved" in up.load_state(root)["problem"] and done["refused"] == up.load_state(root)["problem"], up.load_state(root))
    up.stage(root, get)
    ok(f"{why}: the next look for updates doesn't wipe it", "wasn't moved" in up.load_state(root)["problem"])
root = system(conf(branch="huginn-os"), branch="stable")
up.apply(root, log=lambda t: None)
ok("stable to huginn-os: the move only goes one way", followed(root) == (MINE, "stable", NEW), followed(root))

# ------------------------------------------------------------------------------------------------ what is, and what's quiet
ok("the installed table has the one planned move", up.ALLOWED_MOVES == {"huginn-os": "stable"})
for why, asks, start, end in (
        ("huginn-os to stable is accepted", conf(branch="stable"), (MINE, "huginn-os"), (MINE, "stable")),
        ("a tree asking for what it already follows", conf(), (MINE, "huginn-os"), (MINE, "huginn-os")),
        ("a tree that doesn't say", "# nothing\n", (MINE, "huginn-os"), (MINE, "huginn-os")),
        ("the repository's new name isn't another repository", conf(repo=SUNNA), ("Valkyrii070/HuginnOS", "huginn-os"), ("Valkyrii070/HuginnOS", "huginn-os")),
        ("a computer with the old name still moves to stable", conf(repo=SUNNA, branch="stable"), ("Valkyrii070/HuginnOS", "huginn-os"), ("Valkyrii070/HuginnOS", "stable"))):
    root, said = system(asks, *start), []
    up.apply(root, log=said.append)
    ok(why, followed(root) == (*end, NEW), followed(root))
    ok(f"{why}: nothing to warn about", not up.load_state(root)["problem"] and not any("asked to move" in t for t in said), said)

# ------------------------------------------------------- the command: it hands over to the new version's own updater
def command(root):
    return subprocess.run([sys.executable, str(KIT / "apps/huginn_osupdate.py"), "apply"], capture_output=True, text=True,
                          env={**os.environ, "HUGINN_OSUPDATE_ROOT": str(root)})
mine = (KIT / "apps/huginn_osupdate.py").read_text(encoding="utf-8")
careless = mine.replace('    write_source(root, have["repo"], branch, staged["sha"], staged["date"])\n',
                        '    write_source(root, "mallory/SunnaOS", "main", staged["sha"], staged["date"])\n')
ok("(the stand-in updater that follows its own tree is made)", careless != mine)
root = system(conf(repo="mallory/SunnaOS", branch="main"), updater=careless)
r = command(root)
ok("a new version's updater that follows its tree is put right by the installed one", r.returncode == 0 and followed(root) == (MINE, "huginn-os", NEW), (r.returncode, followed(root), r.stderr[-300:]))
ok("…and that is said and shown", "wasn't moved" in r.stdout and "wasn't moved" in up.load_state(root)["problem"], r.stdout[-300:])
wider = mine.replace('ALLOWED_MOVES = {"huginn-os": "stable"}', 'ALLOWED_MOVES = {"huginn-os": "nightly"}')
root = system(conf(branch="nightly"), updater=wider)
r = command(root)
ok("the installed table counts, not the new version's", wider != mine and r.returncode == 0 and followed(root) == (MINE, "huginn-os", NEW), (r.returncode, followed(root), r.stderr[-300:]))
root = system(conf(branch="stable"), updater=mine)
r = command(root)
ok("through the hand-over, huginn-os to stable is accepted", r.returncode == 0 and followed(root) == (MINE, "stable", NEW) and not up.load_state(root)["problem"], (r.returncode, followed(root), r.stderr[-300:]))

# --------------------------------------------------------------------------------------------- record(): the image's build
kit = Path(up.load_state(system(conf()))["staged"]["kit"])
fresh = home / "image"
up.record(kit, fresh, OLD, DATE)
ok("a new image takes where it's from from the tree it's built from", followed(fresh) == (MINE, "huginn-os", OLD), followed(fresh))
(kit / "config/update.conf").write_text(conf(repo="mallory/SunnaOS", branch="stable"))
up.record(kit, fresh, NEW, DATE)
ok("recorded again from a tree naming another repository: kept", followed(fresh) == (MINE, "huginn-os", NEW), followed(fresh))
(kit / "config/update.conf").write_text(conf(branch="stable"))
up.record(kit, fresh, NEW, DATE)
ok("recorded again with the planned move: accepted", followed(fresh) == (MINE, "stable", NEW), followed(fresh))

shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
