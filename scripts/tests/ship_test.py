#!/usr/bin/env python3
"""Shipping from Forge: a game's builds to itch.io (butler) and Steam (steamcmd), the Ship sheet, and the Build tasks.

butler and steamcmd are stand-ins here that write down what they were asked and answer as the real ones do (a build
number, a BuildID, or a sign-in refused); the downloads come from a server on 127.0.0.1. The project is a Godot one
in a real Git repository, with Windows and Linux builds exported.
Usage: ship_test.py <kit root>   (not as root)"""
import io, os, subprocess, sys, tarfile, tempfile, threading, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = sys.argv[3] if UI else tempfile.mkdtemp(prefix="ship-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
                  GIT_AUTHOR_NAME="Astrid Berg", GIT_AUTHOR_EMAIL="astrid@example.com", GIT_COMMITTER_NAME="Astrid Berg", GIT_COMMITTER_EMAIL="astrid@example.com")
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(k, None)
os.makedirs(home + "/bin", exist_ok=True)
os.environ["PATH"] = home + "/bin:" + os.environ.get("PATH", "/usr/bin:/bin")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
passed = failed = 0
proj = Path(home) / "Projects/Atelier"


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:700], flush=True)


# =============================================================================== Forge's window (a run of its own)
if UI:
    from PySide6.QtCore import QTimer, QEventLoop
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlExpression, qmlContext
    import huginn_app as ha

    def settle(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            self.warnings.connect(lambda ws: [print("WARN", w.toString(), flush=True) for w in ws if "ShipSheet" in w.toString() or "Code.qml" in w.toString()])
            super().load(*a)
            QTimer.singleShot(2000, lambda: check(self))

    def check(engine):
        try:
            check_(engine)
        except Exception as err:                         # noqa: BLE001
            ok("the window's checks ran to the end", False, repr(err))
        QGuiApplication.instance().quit()

    def check_(engine):
        root = engine.rootObjects()[0]

        def ev(code):
            x = QQmlExpression(qmlContext(root), root, code)
            v = x.evaluate()
            v = v[0] if isinstance(v, tuple) else v
            if x.hasError():
                print("ERR", code, x.error().toString(), flush=True)
            return v
        settle(1500)
        names = ev("JSON.stringify(win.bld.tasks.map(function(t){return t.name}))") or ""
        ok("Forge: the Build panel ships to both, and has the Ship sheet", all(n in names for n in ("Ship to itch.io", "Ship to Steam", "Ship Everywhere", "Check What Would Ship", "Shipping…")), names)
        ev("win.runTask('setup:ship')")
        settle(800)
        ok("Shipping… opens the Ship sheet with the project's set-up", ev("win.shipping") is True and ev("Backend.ship.config.itch.project") == "fjordworks/atelier"
           and ev("Backend.ship.version") == "1.0.0", (ev("win.shipping"), ev("JSON.stringify(Backend.ship.config)"), ev("Backend.ship.version")))
        ok("…butler and steamcmd found, the Steam account remembered", bool(ev("Backend.ship.tools.butler")) and ev("Backend.ship.tools.steamSignedIn") is True,
           ev("JSON.stringify(Backend.ship.tools)"))
        ev("Backend.ship.ship('itch')")
        settle(500)
        ok("Ship to itch.io: the sheet closes and the Build panel runs it", ev("win.shipping") is False and ev("win.bottom") == "build")
        for _ in range(60):
            settle(300)
            if not ev("win.bld.running"):
                break
        log = Path(home, "butler-calls.txt").read_text() if Path(home, "butler-calls.txt").exists() else ""
        real = [x for x in log.splitlines() if x.startswith("push") and "--dry-run" not in x and "--userversion 1.0.0" in x]
        ok("…and both channels went up as 1.0.0", len(real) == 2 and ev("win.bld.running") is False, log[-600:])
        ev("Backend.ship.signInSteam()")
        settle(600)
        ok("Sign In for Steam goes to the terminal, for you to type in", ev("win.bottom") == "terminal" and ev("win.term") is True)

    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(proj)]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(0)


import huginn_ship as hs  # noqa: E402


def git(*args):
    return subprocess.run(["git", "-C", str(proj), *args], capture_output=True, text=True, check=True).stdout.strip()


# =============================================================================== the project
(proj / "build/windows").mkdir(parents=True)
(proj / "build/linux").mkdir(parents=True)
(proj / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name="Atelier"\nconfig/version="0.9.2"\n')
(proj / "export_presets.cfg").write_text('[preset.0]\nname="Windows Desktop"\nplatform="Windows Desktop"\nexport_path="build/windows/Atelier.exe"\n'
                                         '[preset.1]\nname="Linux"\nplatform="Linux"\nexport_path="build/linux/Atelier.x86_64"\n'
                                         '[preset.2]\nname="Web"\nplatform="Web"\nexport_path="build/web/index.html"\n')
(proj / "build/windows/Atelier.exe").write_bytes(b"MZ" + b"\0" * 4000)
(proj / "build/windows/Atelier.pck").write_bytes(b"GDPC" + b"\0" * 20000)
(proj / "build/windows/Atelier.pdb").write_bytes(b"\0" * 300)
(proj / "build/windows/steam_appid.txt").write_text("2481730\n")
(proj / "build/linux/Atelier.x86_64").write_bytes(b"\x7fELF" + b"\0" * 4000)
(proj / "build/linux/Atelier.x86_64").chmod(0o755)
(proj / "build/linux/Atelier.pck").write_bytes(b"GDPC" + b"\0" * 20000)
(proj / ".gitignore").write_text("build/\n")
subprocess.run(["git", "init", "-q", "-b", "main", str(proj)], check=True)
for msg in ("Start the project", "Add the north shore", "Fix the bridge dropping out after the second checkpoint"):
    (proj / "log.txt").write_text(msg)
    git("add", "-A")
    git("commit", "-qm", msg)

ok("the version, from Godot's project", hs.detect_version(proj) == "0.9.2")
ue = Path(home) / "ue"
(ue / "Config").mkdir(parents=True)
(ue / "Config/DefaultGame.ini").write_text("[/Script/EngineSettings.GeneralProjectSettings]\nProjectID=1\nProjectVersion=1.4.0.0\n")
(ue / "x").mkdir()
(Path(home) / "npm").mkdir()
(Path(home) / "npm/package.json").write_text('{"name": "x", "version": "2.1.0"}')
ok("…from Unreal's settings and package.json", hs.detect_version(ue) == "1.4.0.0" and hs.detect_version(Path(home) / "npm") == "2.1.0" and hs.detect_version(Path(home) / "ue/x") == "")
sug = {s["folder"]: s for s in hs.suggestions(proj)}
ok("the build folders a project has, and their systems", sug.get("build/windows", {}).get("platform") == "windows" and sug.get("build/linux", {}).get("platform") == "linux"
   and sug.get("build/web", {}).get("platform") == "web" and sug["build/web"]["there"] is False, sug)
lo = hs.look_over(proj / "build/windows", "windows", True, hs.EXCLUDE)
texts = " | ".join(t for _l, t in lo["problems"])
ok("looked over: the Windows build, steam_appid.txt flagged, its .pdb left out", lo["files"] == 3 and "steam_appid.txt" in texts and "1 debug file" in texts
   and not any(level == "error" for level, _t in lo["problems"]), lo)
(proj / "build/empty").mkdir()
ok("…a folder that isn't there, or is empty, or holds no program for its system: said", hs.look_over(proj / "build/mac", "mac")["problems"][0][0] == "error"
   and hs.look_over(proj / "build/empty", "linux")["problems"][0][0] == "error" and hs.look_over(proj / "build/linux", "windows")["problems"][0][0] == "error"
   and hs.look_over(proj / "build/windows", "linux")["problems"][0][0] == "warning")
ok("channel names say the system", hs.platform_of("windows-beta") == "windows" and hs.platform_of("win-demo") == "windows" and hs.platform_of("html5") == "web"
   and hs.platform_of("linux") == "linux" and hs.platform_of("soundtrack") == "")
vdf = hs.app_build("2481730", [{"folder": "build/windows", "depot": "2481731"}, {"folder": "build/linux", "depot": "2481732"}], proj, '0.9.2: the "bridge" fix\\now', Path("/o"),
                   "beta", False, ["*.pdb"])
ok("Steam's app build script: inline depots, each folder its own root, quotes kept safe", '"AppID" "2481730"' in vdf and '"SetLive" "beta"' in vdf and '"Preview"' not in vdf
   and f'"ContentRoot" "{proj}/build/linux"' in vdf and '"FileExclusion" "*.pdb"' in vdf and '\\"bridge\\" fix\\\\now' in vdf and vdf.count('"LocalPath" "*"') == 2, vdf)
vdf2 = hs.app_build("1", [], proj, "x", Path("/o"), "default", True)
ok("…the default branch never set live from here; Preview when only checking", '"SetLive"' not in vdf2 and '"Preview" "1"' in vdf2)
ok("patch notes: the commits, newest first", hs.default_notes(proj).splitlines()[:2] == ["- Fix the bridge dropping out after the second checkpoint", "- Add the north shore"],
   hs.default_notes(proj))

# =============================================================================== the stand-ins
(Path(home) / "bin/butler").write_text(f"""#!/bin/sh
echo "$@" >> {home}/butler-calls.txt
case "$1" in
  version) echo "v15.24.0, built on Jun 12 2026"; exit 0 ;;
  login) echo "Opening the browser"; mkdir -p "$HOME/.config/itch"; echo key > "$HOME/.config/itch/butler_creds"; exit 0 ;;
esac
if [ -f {home}/butler-mode ] && [ "$(cat {home}/butler-mode)" = "nologin" ]; then echo "Please run butler login first: not logged in"; exit 1; fi
echo "> For channel \\`${{3##*:}}\\`: last build is 1083300, downloading its signature"
echo "∙ Pushing 21.0 KiB (2 files, 0 dirs, 0 symlinks)"
case "$*" in *--dry-run*) echo "Dry run: would push"; exit 0 ;; esac
echo "✓ Added 12 KiB fresh data (12 KiB gzipped)"
echo "→ Build is now processing, should be up in a bit (build #1083321)."
""")
(Path(home) / "bin/butler").chmod(0o755)
steamdir = Path(home) / "Steam"
(steamdir / "config").mkdir(parents=True)
(Path(home) / "bin/steamcmd").write_text(f"""#!/bin/sh
echo "$@" >> {home}/steamcmd-calls.txt
mode=$(cat {home}/steam-mode 2>/dev/null)
if [ "$mode" = "guard" ]; then echo "Logging in user '$2' to Steam Public...FAILED (Account Logon Denied)"; echo "Login Failure: Account Logon Denied"; exit 5; fi
for a in "$@"; do case "$a" in *.vdf) cp "$a" {home}/last-app-build.vdf ;; esac; done
echo "Logging in user '$2' to Steam Public...OK"
echo "Successfully finished AppID 2481730 build (BuildID 16204411)."
""")
(Path(home) / "bin/steamcmd").chmod(0o755)
(steamdir / "config/config.vdf").write_text('"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t}\n\t"Accounts"\n\t{\n\t\t"fjordworks_builds"\n\t\t{\n\t\t\t"SteamID"\t"7656"\n\t\t}\n\t}\n}\n')
ok("butler and steamcmd found on the PATH", hs.find_butler({}) == f"{home}/bin/butler" and hs.find_steamcmd({}) == f"{home}/bin/steamcmd")
ok("Steam remembers this account (its config.vdf), not another", hs.steam_signed_in(f"{home}/bin/steamcmd", "fjordworks_builds") and not hs.steam_signed_in(f"{home}/bin/steamcmd", "someone_else"))
ok("itch.io: not signed in until butler login has been", not hs.itch_signed_in())
subprocess.run([f"{home}/bin/butler", "login"], capture_output=True)
ok("…and signed in after", hs.itch_signed_in())

# =============================================================================== shipping
hs.save_project(proj, {"itch": {"project": "fjordworks/atelier", "channels": [{"folder": "build/windows", "channel": "windows"}, {"folder": "build/linux", "channel": "linux"}]},
                       "steam": {"app": "2481730", "branch": "beta", "depots": [{"folder": "build/windows", "depot": "2481731"}, {"folder": "build/linux", "depot": "2481732"}]}})
hs.save_user({"steamLogins": {"2481730": "fjordworks_builds"}})
lines = []
e = hs.push(proj, "itch", True, lines.append)
calls = Path(home, "butler-calls.txt").read_text().splitlines()
ok("Check What Would Ship: butler's dry run, nothing kept", e["results"] and all(r["ok"] for r in e["results"]) and all("--dry-run" in c for c in calls if c.startswith("push"))
   and hs.history(proj) == [], (e, calls))
Path(home, "butler-calls.txt").unlink()
lines = []
e = hs.push(proj, "itch", False, lines.append)
calls = [c for c in Path(home, "butler-calls.txt").read_text().splitlines() if c.startswith("push")]
ok("to itch.io: each folder to its channel, with the version, only if it changed, leaving out debug files",
   calls == [f"push {proj}/build/windows fjordworks/atelier:windows --userversion 0.9.2 --if-changed " + " ".join(f"--ignore {p}" for p in hs.EXCLUDE),
             f"push {proj}/build/linux fjordworks/atelier:linux --userversion 0.9.2 --if-changed " + " ".join(f"--ignore {p}" for p in hs.EXCLUDE)], calls)
ok("…its build numbers kept, and said", [r.get("id") for r in e["results"]] == ["1083321", "1083321"] and any("✓ itch.io fjordworks/atelier:windows: up, build 1083321" in x for x in lines), lines[-4:])
ok("…the release kept with its commit and notes", hs.history(proj)[-1]["commit"] == git("rev-parse", "HEAD") and hs.history(proj)[-1]["version"] == "0.9.2"
   and "Fix the bridge" in hs.history(proj)[-1]["notes"])
(proj / "log.txt").write_text("after")
git("commit", "-qam", "Larger menu text on small screens")
ok("patch notes now start after that release", hs.default_notes(proj) == "- Larger menu text on small screens", hs.default_notes(proj))
hs.save_next(proj, "0.9.3", "- Larger menu text on small screens", True)
lines = []
e = hs.push(proj, "steam", False, lines.append)
sc = Path(home, "steamcmd-calls.txt").read_text().strip().splitlines()[-1]
script = Path(home, "last-app-build.vdf").read_text()
ok("to Steam: steamcmd with the remembered account and the build script", sc.startswith("+login fjordworks_builds +run_app_build ") and sc.endswith(" +quit")
   and '"Desc" "0.9.3: Larger menu text on small screens"' in script and '"SetLive" "beta"' in script and '"2481732"' in script, (sc, script))
ok("…up as BuildID 16204411, live on beta", e["results"][0]["ok"] and e["results"][0]["id"] == "16204411" and "live on beta" in e["results"][0]["words"], e)
ok("…tagged v0.9.3 in Git, and the next release's notes cleared", git("tag", "--list") == "v0.9.3" and hs.next_release(proj) == {}, (git("tag", "--list"), hs.next_release(proj)))
Path(home, "steam-mode").write_text("guard")
e = hs.push(proj, "steam", False, lambda x: None)
ok("Steam Guard wanted: said plainly, with what to do", not e["results"][0]["ok"] and any("Steam Guard" in h for h in e["results"][0]["hints"]), e)
Path(home, "steam-mode").unlink()
Path(home, "butler-mode").write_text("nologin")
e = hs.push(proj, "itch", False, lambda x: None)
ok("butler not signed in: said, with what to do", not e["results"][0]["ok"] and any("Sign In" in h for h in e["results"][0]["hints"]), e)
Path(home, "butler-mode").unlink()
cfg = hs.load_project(proj)
cfg["itch"]["channels"].append({"folder": "build/mac", "channel": "mac"})
hs.save_project(proj, cfg)
Path(home, "butler-calls.txt").unlink()
lines = []
e = hs.push(proj, "all", False, lines.append)
ok("a build that isn't there: nothing goes up anywhere", not Path(home, "butler-calls.txt").exists() and not e["results"][0]["ok"] and any("✗" in x and "build/mac" in x for x in lines), lines)
cfg["itch"]["channels"].pop()
cfg["steam"]["branch"] = "default"
hs.save_project(proj, cfg)
lines = []
e = hs.push(proj, "steam", False, lines.append)
script = Path(home, "last-app-build.vdf").read_text()
ok("the default branch: up, and said it's set live on Steamworks' site", e["results"][0]["ok"] and '"SetLive"' not in script and "not live anywhere yet" in e["results"][0]["words"]
   and any("Steamworks' site" in x for x in lines), (e, lines[:4]))
cfg["steam"]["branch"] = "beta"
hs.save_project(proj, cfg)
cli = subprocess.run([sys.executable, SRC + "/apps/huginn_ship.py", "push", ".", "--to", "itch", "--check"], cwd=proj, capture_output=True, text=True, timeout=120)
ok("from the command line, as Forge's tasks run it", cli.returncode == 0 and "Checking what would ship Atelier" in cli.stdout and "✓ itch.io" in cli.stdout, cli.stdout[-500:] + cli.stderr[-300:])

# =============================================================================== getting the tools, from a server here
butler_zip = io.BytesIO()
with zipfile.ZipFile(butler_zip, "w") as z:
    z.writestr("butler", "#!/bin/sh\necho 'v15.24.0, built on Jun 12 2026'\n")
    z.writestr("7z.so", "x")
evil_zip = io.BytesIO()
with zipfile.ZipFile(evil_zip, "w") as z:
    z.writestr("butler", "#!/bin/sh\necho v1\n")
    z.writestr("../../escape.sh", "x")
tgz = io.BytesIO()
with tarfile.open(fileobj=tgz, mode="w:gz") as t:
    for name, body in (("steamcmd.sh", b"#!/bin/sh\necho steamcmd\n"), ("linux32/steamcmd", b"\x7fELF")):
        info = tarfile.TarInfo(name)
        info.size = len(body)
        info.mode = 0o755
        t.addfile(info, io.BytesIO(body))
FILES = {"/butler": butler_zip.getvalue(), "/evil": evil_zip.getvalue(), "/steamcmd.tgz": tgz.getvalue()}


class Serve(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = FILES.get(self.path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Length", str(len(body or b"")))
        self.end_headers()
        self.wfile.write(body or b"")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Serve)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
from hashlib import sha256  # noqa: E402
from unittest.mock import patch  # noqa: E402
from urllib.request import urlopen  # noqa: E402


def fetch_fixture(url):
    with urlopen(url) as response:
        return response.read()


with patch.object(subprocess, "Popen") as launched:
    v = hs.get_butler(base + "/butler", fetch=fetch_fixture, sha256=sha256(FILES["/butler"]).hexdigest())
    where = hs.get_steamcmd(base + "/steamcmd.tgz", fetch=fetch_fixture, sha256=sha256(FILES["/steamcmd.tgz"]).hexdigest())
    launched.assert_not_called()
ok("Get butler: verified fixture unpacked into Sunna's tools", v.startswith("v15.24.0") and os.access(hs.TOOLS / "butler/butler", os.X_OK), v)
try:
    hs.get_butler(base + "/evil", dest=Path(home) / "evil-butler", fetch=fetch_fixture, sha256=sha256(FILES["/evil"]).hexdigest())
    ok("a download that would write outside its folder is refused", False)
except OSError:
    ok("a download that would write outside its folder is refused", not (Path(home) / "escape.sh").exists() and not (Path(home) / "evil-butler").exists())
ok("Get steamcmd: Valve's unpacked, ready to sign in", where == str(hs.TOOLS / "steamcmd/steamcmd.sh") and os.access(where, os.X_OK))
ok("…and found there when it isn't on the PATH", hs.find_steamcmd({}) == f"{home}/bin/steamcmd" and hs.find_steamcmd({"steamcmd": where}) == where)
sdk = Path(home) / "sdk/tools/ContentBuilder/builder_linux"
sdk.mkdir(parents=True)
(sdk / "steamcmd.sh").write_text("#!/bin/sh\n")
(sdk / "steamcmd.sh").chmod(0o755)
ok("…or the Steamworks SDK's", hs.find_steamcmd({"steamworksSdk": str(Path(home) / "sdk")}) == str(sdk / "steamcmd.sh"))
srv.shutdown()

# =============================================================================== Forge: the tasks and the sheet's side
from forge_core import build as hb  # noqa: E402
names = [t["name"] for t in hb.tasks(proj, {"godot": "/usr/bin/true"})]
ok("the Build panel: a task for each place, and Shipping…", all(n in names for n in ("Ship to itch.io", "Ship to Steam", "Ship Everywhere", "Check What Would Ship", "Shipping…")), names)
bare = Path(home) / "Projects/Bare"
bare.mkdir(parents=True)
(bare / "project.godot").write_text("config_version=5\n")
ok("…a game not set up yet: only Ship to Steam or itch.io…", [t["name"] for t in hb.tasks(bare, {"godot": "/usr/bin/true"}) if "hip" in t["name"]] == ["Ship to Steam or itch.io…"])
from PySide6.QtCore import QCoreApplication  # noqa: E402
app = QCoreApplication.instance() or QCoreApplication(sys.argv)
import huginn_shipping as hsh  # noqa: E402
sp = hsh.Shipping(lambda: str(proj))
asked = []
sp.wantsTask.connect(asked.append)
sp.wantsTerminal.connect(asked.append)
sp.refresh()
ok("the sheet: the set-up, the version, the notes since the last release", sp.config["itch"]["project"] == "fjordworks/atelier" and sp.version == "0.9.2"
   and sp.notes == "" and sp.ready == {"itch": True, "steam": True}, (sp.version, repr(sp.notes), sp.ready))
ok("…the tools, who's signed in, the releases so far", sp.tools["butler"] and sp.tools["itchSignedIn"] and sp.tools["steamSignedIn"] and sp.tools["login"] == "fjordworks_builds"
   and [r["version"] for r in sp.releases][-2:] == ["0.9.3", "0.9.2"], (sp.tools, [r["version"] for r in sp.releases]))
sp.setNext("1.0.0", "- First release", True)
ok("the next release kept for the tasks", hs.next_release(proj) == {"version": "1.0.0", "notes": "- First release", "tag": True})
cfg = dict(sp.config)
cfg["itch"] = dict(cfg["itch"], project="fjordworks/atelier-demo")
sp.setConfig(cfg)
ok("a change in the sheet goes into .huginn-ship.json for the team", hs.load_project(proj)["itch"]["project"] == "fjordworks/atelier-demo")
sp.setLogin("other_builds")
ok("the account that uploads is yours, kept apart, for this app", hs.load_user()["steamLogins"]["2481730"] == "other_builds" and "steamLogins" not in hs.load_project(proj)
   and sp.tools["steamSignedIn"] is False)
sp.signInSteam()
sp.ship("itch")
ok("Sign In: steamcmd in the terminal; Ship: the Build panel's task", asked == [f"{home}/bin/steamcmd +login other_builds +quit", "ship:itch"], asked)
sp.lookOver()
ok("Look Them Over: each folder and where it goes", len(sp.checks) >= 4 and any(c["level"] == "warning" and "steam_appid" in c["text"] for c in sp.checks), sp.checks)
sp.setLogin("fjordworks_builds")
cfg["itch"] = dict(cfg["itch"], project="fjordworks/atelier")
sp.setConfig(cfg)

# =============================================================================== the window
proc = subprocess.Popen([sys.executable, __file__, SRC, "ui", home], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out, err = proc.communicate(timeout=300)
for line in out.splitlines():
    if line.startswith(("ok  ", "FAIL", "WARN", "ERR")):
        print(line)
        if line.startswith(("ok  ", "FAIL")):
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
if "passed," not in out:
    failed += 1
    print("FAIL the window's run ended badly", err[-1500:])
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 40 else 0)
