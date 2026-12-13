#!/usr/bin/env python3
"""The steps of .github/workflows/promote.yml (dev to stable), taken out of the file and run with bash on made-up
repositories in a temp folder, with a stand-in for GitHub's gh. What GitHub itself does (permissions, inputs, whether a
workflow's push is accepted) isn't covered. Needs git; nothing touches the network or this repository.
Usage: promote_workflow_test.py <kit root>"""
import json, os, re, shutil, subprocess, sys, tempfile, textwrap
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = Path(tempfile.mkdtemp(prefix="promote-"))
WORKFLOW = (KIT / ".github/workflows/promote.yml").read_text(encoding="utf-8")

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond: passed += 1
    else:
        failed += 1
        print("FAIL", what, extra)

def step(name: str) -> str:
    """The script of the step called `name`."""
    found = re.search(rf"^      - name: {re.escape(name)}\n(?:        .*\n)*?        run: \|\n((?:          .*\n|\n)+)", WORKFLOW, re.M)
    assert found, name
    return textwrap.dedent(found.group(1))
env = {"PATH": f"{home}/bin:{os.environ['PATH']}", "HOME": str(home), "RUNNER_TEMP": str(home / "runner"), "GITHUB_REPOSITORY": "astrid/SunnaOS",
       "GITHUB_OUTPUT": str(home / "output"), "GITHUB_STEP_SUMMARY": str(home / "summary"), "GIT_CONFIG_GLOBAL": str(home / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
for d in ("bin", "runner"):
    (home / d).mkdir()
(home / "gitconfig").write_text("[user]\nname = Astrid\nemail = astrid@example.org\n[init]\ndefaultBranch = dev\n[advice]\ndetachedHead = false\n")
def run(name, where, **more):
    r = subprocess.run(["bash", "-e", "-c", step(name)], cwd=where, env={**env, **more}, capture_output=True, text=True)   # (as GitHub runs a step)
    return r.returncode, r.stdout + r.stderr
def git(where, *argv):
    return subprocess.run(["git", *argv], cwd=where, env=env, check=True, capture_output=True, text=True).stdout.strip()

# ------------------------------------------------------------------------------------------------- which commits may go
hub, work = home / "hub.git", home / "work"
git(home, "init", "-q", "--bare", str(hub)); git(home, "clone", "-q", str(hub), str(work))
git(work, "checkout", "-q", "-B", "dev")
def commit(title):
    git(work, "commit", "-q", "--allow-empty", "-m", title)
    return git(work, "rev-parse", "HEAD")
first = commit("one"); git(work, "push", "-q", "origin", "dev", "dev:stable", "dev:huginn-os")
second = commit("two"); git(work, "push", "-q", "origin", "dev")
git(work, "checkout", "-q", "-b", "kepler/x"); loose = commit("not on dev"); git(work, "push", "-q", "origin", "kepler/x")
git(work, "checkout", "-q", "-b", "hotfix/crash", "origin/stable"); fix = commit("a fix"); git(work, "push", "-q", "origin", "hotfix/crash")
def there():
    return tuple(git(hub, "rev-parse", b) for b in ("stable", "huginn-os"))
def checkout(sha):
    where = home / "checkout"
    shutil.rmtree(where, ignore_errors=True)
    git(home, "clone", "-q", str(hub), str(where)); git(where, "checkout", "-q", sha)
    return where
ID, FORWARD = "The commit id is a whole one", "It's on dev or a hotfix branch, and stable and huginn-os can move forward to it"
PUSH = "Move stable and huginn-os forward to it"
ok("a whole commit id is taken", run(ID, home, SHA=second)[0] == 0)
for bad in ("", second[:12], "dev", second + "; touch x", second.upper().replace("0", "G")):
    ok(f"not a whole commit id: {bad[:14]!r} is refused", run(ID, home, SHA=bad)[0] != 0)
code, said = run(FORWARD, checkout(second), SHA=second)
ok("the tip of dev can go, and stable's commit is noted to compare with", code == 0 and f"stable={first}" in (home / "output").read_text(), said)
ok("a hotfix branch's commit can go", run(FORWARD, checkout(fix), SHA=fix)[0] == 0)
code, said = run(FORWARD, checkout(loose), SHA=loose)
ok("a commit that's only on an agent's branch can't", code != 0 and "isn't on dev" in said, said)

# ------------------------------------------------------------------------------------------------------- moving them
code, said = run(PUSH, checkout(fix), SHA=fix)
ok("both branches move in one push", code == 0 and there() == (fix, fix), (said, there()))
code, said = run(FORWARD, checkout(second), SHA=second)
ok("then dev can't go until stable is merged back into it", code != 0 and "merge stable into the branch first" in said, said)
code, said = run(PUSH, checkout(second), SHA=second)
ok("even pushed anyway, nothing is rewound, and it says what to do", code != 0 and there() == (fix, fix) and "push --atomic origin" in said, (said, there()))
git(work, "checkout", "-q", "dev"); git(work, "merge", "-q", "--no-edit", fix); merged = git(work, "rev-parse", "HEAD"); git(work, "push", "-q", "origin", "dev")
ok("merged back, it can", run(FORWARD, checkout(merged), SHA=merged)[0] == 0)
extra = commit("only on huginn-os"); git(work, "push", "-q", "origin", "HEAD:huginn-os"); git(work, "reset", "-q", "--hard", merged)
code, said = run(PUSH, checkout(merged), SHA=merged)
ok("when one of the two can't move, neither does", code != 0 and there() == (fix, extra), (said, there()))

# ----------------------------------------------------------------------------------------------- CI for that commit
CI = "CI passed for exactly this commit"
(home / "bin/gh").write_text("""#!/bin/sh
# gh api <address>: the made-up answer
case "$2" in */runs?head_sha=*) f=runs ;; *) f=jobs ;; esac
[ "$f" = jobs ] && case "$2" in */runs/7/*) ;; *) echo "asked for the wrong run: $2" >&2; exit 1 ;; esac
cat "$ANSWERS/$f.json"
""")
(home / "bin/gh").chmod(0o755)
def ci(branch="dev", **jobs):
    got = {"lint": "success", "compositor": "success", "smoke": "success", "tests": "success", "packages": "skipped", **jobs}
    runs = [{"id": 6, "head_branch": branch, "created_at": "2026-12-10T00:00:00Z"}, {"id": 7, "head_branch": branch, "created_at": "2026-12-11T00:00:00Z"}]
    (home / "runs.json").write_text(json.dumps({"workflow_runs": runs if branch else []}))
    (home / "jobs.json").write_text(json.dumps({"jobs": [{"name": k, "conclusion": v, "status": "in_progress" if v is None else "completed"} for k, v in got.items()]}))
    return run(CI, home, SHA=second, ANSWERS=str(home))
ok("green CI on dev is enough, from its newest run", ci()[0] == 0, ci()[1])
ok("…and on a hotfix branch", ci("hotfix/crash")[0] == 0)
ok("CI that ran only on another branch doesn't count", "hasn't run" in ci("kepler/x")[1] and ci("kepler/x")[0] != 0)
ok("no CI at all: refused", ci("")[0] != 0)
for job, how in (("smoke", "failure"), ("tests", None), ("compositor", "cancelled"), ("lint", "skipped")):
    code, said = ci(**{job: how})
    ok(f"{job} {how or 'still running'}: refused, and named", code != 0 and f"CI's {job} job" in said, said)

# --------------------------------------------------------------------------------------------------------- prebuilt/
BUILT = "The tree is sound, and prebuilt/ is for its sources"
code, said = run(BUILT, KIT)
ok("this tree's ready-built parts are for its sources, so it could be promoted", code == 0, said)
tree = home / "tree"
for d in ("apps", "shell", "tokens", "config", "compositor", "third_party/smithay", "qt", "gtk", "prebuilt"):
    shutil.copytree(KIT / d, tree / d, ignore=shutil.ignore_patterns("target", "__pycache__"), symlinks=True)
for changed, named in (("compositor/src/main.rs", "the compositor:"), ("gtk/menus.c", "the GTK menu module:"), ("qt/CMakeLists.txt", "the Qt look for Qt")):
    was = (tree / changed).read_bytes()
    (tree / changed).write_bytes(was + b"\n")
    code, said = run(BUILT, tree)
    ok(f"{changed} changed since: refused, and said which", code != 0 and said.count("::error::") >= 1 and all(named in line for line in said.splitlines() if "::error::" in line), said)
    (tree / changed).write_bytes(was)
(tree / "apps/huginn_app.py").write_text("def broken(:\n")
ok("Python that doesn't compile: refused", run(BUILT, tree)[0] != 0)

# ------------------------------------------------------------------------------------------------------------ the suites
def suites(listed, new, stable):
    """Run the step with this list, and these suites' results in the commit and on stable."""
    place = home / "suites"
    shutil.rmtree(place, ignore_errors=True)
    for side, results in (("new", new), ("stable", stable)):
        (place / side / "scripts/tests").mkdir(parents=True); (place / side / ".github").mkdir()
        (place / side / "scripts/setup-test-env.sh").write_text('cat > /dev/null; exec sh "scripts/tests/$3.py"\n')   # (run PYTHON SUITE)
        for name, result in results.items():
            (place / side / f"scripts/tests/{name}.py").write_text(f"exit {result}\n")
    (place / "new/.github/promote-suites.txt").write_text(listed)
    return run("Suites", place)
code, said = suites("# a comment\n\na always\nb\n", {"a": 0, "b": 0}, {"a": 0, "b": 0})
ok("all pass: it can go, and every one was run", code == 0 and "a: passed" in said and "b: passed" in said, said)
code, said = suites("a\nb\nc\n", {"a": 0, "b": 1, "c": 0}, {"a": 0, "b": 0, "c": 0})
ok("one that passes on stable fails: refused, after running the rest", code != 0 and "::error::b failed" in said and "c: passed" in said, said)
code, said = suites("a\nb\n", {"a": 0, "b": 1}, {"a": 0, "b": 1})
ok("one that fails on stable too: said, not counted", code == 0 and "::warning::b" in said, said)
ok("an update suite must pass whatever stable does", suites("a always\n", {"a": 1}, {"a": 1})[0] != 0)
ok("a new suite that fails: refused", suites("a\n", {"a": 1}, {})[0] != 0)
ok("a listed suite the commit took away: refused", suites("a\nb\n", {"a": 0}, {"a": 0, "b": 0})[0] != 0)
ok("an empty list: refused", suites("# none\n", {}, {})[0] != 0)

# ------------------------------------------------------------------------------------------------------- the list itself
names = [line.split() for line in (KIT / ".github/promote-suites.txt").read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
ok("every listed suite is there, once", len({n[0] for n in names}) == len(names) > 5 and all((KIT / f"scripts/tests/{n[0]}.py").is_file() for n in names),
   [n[0] for n in names if not (KIT / f"scripts/tests/{n[0]}.py").is_file()])
ok("the update suites must always pass", {"osupdate_test", "osupdate_finish_test", "osupdate_testswitch_test", "osupdate_origin_test", "ubuntu_move_test"}
   <= {n[0] for n in names if n[1:] == ["always"]} and all(n[1:] in ([], ["always"]) for n in names))
ok("only the last job may write, and it runs nothing from the commit", WORKFLOW.count("contents: write") == 1 and "scripts/" not in WORKFLOW.split("\n  promote:", 1)[1])
ok("nothing is ever forced", "--force" not in WORKFLOW and "push -f" not in WORKFLOW)

shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
