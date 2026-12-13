"""huginn_pk.py: Ubuntu's packages through PackageKit, telling it a person is there to give the password (pkgcli
says interactive=false when it has no terminal, so polkit never asks and the install fails with "Failed to obtain
authentication"). Against a stand-in for PackageKit's D-Bus transactions; and huginn_packages.install (Code's
languages, Huginn AI) and the App Store's command both going through it.

Checked once against the real PackageKit in the build root (2026-11-29): refresh, install, "Already in.", an unknown
name, remove, and without permission "The password wasn't given" where pkgcli says "Failed to obtain authentication";
PackageKit's log shows interactive=true from this and interactive=false from pkgcli.

    python3 scripts/tests/pk_test.py [kit]"""
import subprocess
import sys
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(KIT / "apps"))
import huginn_debapps  # noqa: E402
import huginn_packages  # noqa: E402
import huginn_pk as pk  # noqa: E402

ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"ok   {name}")
    else:
        bad += 1
        print(f"FAIL {name}  {str(info)[:300]}")


class FakePK:
    """PackageKit's transactions, as seen from here: (exit, error, [(info, id)])."""

    def __init__(self, archive=None, installed=(), refresh_ok=True, allowed=True):
        self.archive = archive or {"gopls": ["gopls;0.18-1;amd64;resolute", "gopls;0.18-1;arm64;resolute"],
                                   "golang-go": ["golang-go;2:1.24;amd64;resolute"], "fonts-x": ["fonts-x;1.0;all;resolute"]}
        self.installed, self.refresh_ok, self.allowed = set(installed), refresh_ok, allowed
        self.calls = []

    def transaction(self, method, args, signature, say=print):
        self.calls.append((method, args, signature))
        if method == "RefreshCache":
            return (pk.EXIT_SUCCESS, "", []) if self.refresh_ok else (2, "Failed to download lists", [])
        if method == "Resolve":
            flt, names = args
            out = []
            for n in names:
                if n in self.installed:
                    out.append((pk.INFO_INSTALLED, self.archive.get(n, [f"{n};1;amd64;installed"])[0]))
                elif flt != pk.FILTER_INSTALLED:
                    out += [(pk.INFO_AVAILABLE, i) for i in self.archive.get(n, [])]
            return pk.EXIT_SUCCESS, "", out
        if not self.allowed:
            return 2, "Failed to obtain authentication.", []
        if method == "InstallPackages":
            self.installed |= {i.split(";")[0] for i in args[1]}
        if method == "RemovePackages":
            self.installed -= {i.split(";")[0] for i in args[1]}
        return pk.EXIT_SUCCESS, "", []


said = []
check("asks with the person there: interactive=true", "interactive=true" in pk.hints() and "background=false" in pk.hints())
f = FakePK()
check("install: lists first when asked, then this computer's own architecture, trusted packages only",
      pk.main(["pk", "install", "--refresh", "gopls", "golang-go"], f, said.append, "amd64") == 0
      and [c[0] for c in f.calls] == ["RefreshCache", "Resolve", "InstallPackages"]
      and f.calls[2][1] == (pk.FLAG_ONLY_TRUSTED, ["gopls;0.18-1;amd64;resolute", "golang-go;2:1.24;amd64;resolute"])
      and f.calls[1][1][0] == pk.FILTER_NONE, f.calls)
check("…an architecture-free package by 'all'", pk.pick([(2, "fonts-x;1.0;all;resolute")], ["fonts-x"], "amd64") == (["fonts-x;1.0;all;resolute"], [], []))
f2 = FakePK(installed={"gopls"})
said.clear()
check("…what's already in is left alone; all in: done, nothing installed", pk.main(["pk", "install", "gopls"], f2, said.append, "amd64") == 0
      and [c[0] for c in f2.calls] == ["Resolve"] and said[-1] == "Already in.")
said.clear()
check("…a name Ubuntu hasn't: said, and nothing asked for", pk.main(["pk", "install", "nope-pkg"], FakePK(), said.append, "amd64") == 1
      and "no package called nope-pkg" in said[-1])
said.clear()
check("…the password not given: said plainly", pk.main(["pk", "install", "gopls"], FakePK(allowed=False), said.append, "amd64") == 1
      and said[-1] == "The password wasn't given, so nothing was changed.", said)
said.clear()
check("…the lists not fetched: is it online?", pk.main(["pk", "install", "--refresh", "gopls"], FakePK(refresh_ok=False), said.append, "amd64") == 1
      and "Is the computer online?" in said[-1])
f3 = FakePK(installed={"gopls"})
check("remove: what's installed, dependants allowed (as apt-get remove), no autoremove",
      pk.main(["pk", "remove", "gopls"], f3, said.append, "amd64") == 0 and f3.calls[-1][0] == "RemovePackages"
      and f3.calls[-1][1] == (pk.FLAG_ONLY_TRUSTED, ["gopls;0.18-1;amd64;resolute"], True, False) and f3.calls[0][1][0] == pk.FILTER_INSTALLED)
check("…already gone: fine", pk.main(["pk", "remove", "gopls"], FakePK(), said.append, "amd64") == 0)
check("refuses what isn't a package name, and other verbs", pk.main(["pk", "install", "-y; rm -rf ~"], FakePK(), said.append) == 2
      and pk.main(["pk", "purge", "x"], FakePK(), said.append) == 2 and pk.main(["pk", "install"], FakePK(), said.append) == 2)


class Gone:
    def transaction(self, *a, **k):
        raise OSError("The name org.freedesktop.PackageKit was not provided by any .service files")


said.clear()
check("no PackageKit at all: said", pk.main(["pk", "install", "gopls"], Gone(), said.append) == 1 and said[-1].startswith("PackageKit couldn't be reached"), said)

# the apps
cmd = [sys.executable or "python3", str(KIT / "apps/huginn_pk.py")]
check("its command line", pk.command("install", ["clangd", "gdb"], True) == cmd + ["install", "--refresh", "clangd", "gdb"]
      and pk.command("remove", ["vlc"], True) == cmd + ["remove", "vlc"])
ran = []


def run(c, **kw):
    ran.append(c)
    return subprocess.CompletedProcess(c, 1 if "broken" in c else 0, "Putting in clangd\nThe password wasn't given, so nothing was changed.\n" if "broken" in c else "", "")


check("Code's languages and Sunna AI: through huginn_pk.py, lists fetched when stale",
      huginn_packages.install(["clangd", "gdb"], run=run, which=lambda n: "/usr/bin/pkgcli", stale=True) == ""
      and ran[-1] == cmd + ["install", "--refresh", "clangd", "gdb"], ran)
check("…and why not, in its own sentence", huginn_packages.install(["broken"], run=run, which=lambda n: "/usr/bin/pkgcli", stale=False)
      == "The password wasn't given, so nothing was changed." and ran[-1] == cmd + ["install", "broken"])
check("…without PackageKit: apt-get under pkexec, as before", (huginn_packages.install(["clangd"], run=run, which=lambda n: None, stale=True), ran[-1][0])[1] == "pkexec")
check("the App Store: the same", huginn_debapps.command("install", "krita", True, which=lambda n: "/usr/bin/pkgcli") == cmd + ["install", "--refresh", "krita"])
check("nothing here runs pkgcli for an install any more",
      not any("pkgcli\", \"install" in (KIT / f"apps/{m}.py").read_text() or "pkgcli install" in (KIT / f"apps/{m}.py").read_text()
              for m in ("huginn_packages", "huginn_debapps")))
rule = (KIT / "config/overlay/etc/polkit-1/rules.d/50-huginn-software.rules").read_text()
code = "".join(ln for ln in rule.splitlines(True) if not ln.lstrip().startswith("//"))
check("no password to put in Ubuntu's signed packages: an administrator at this computer, and nothing more",
      '"org.freedesktop.packagekit.package-install"' in code and "subject.local" in code and "subject.active" in code
      and 'isInGroup("sudo")' in code and "untrusted" not in code and "remove" not in code and code.count("Result.YES") == 1, code)
check("…kept on an installed system and through updates (only the live session's rule is taken away)",
      all("50-huginn-software" not in (KIT / f"apps/{m}.py").read_text() for m in ("huginn_install_engine", "huginn_osupdate")))
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
