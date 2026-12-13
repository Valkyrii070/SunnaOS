#!/usr/bin/env python3
"""The Game Mode app and Decky Loader (asked for in testing on the PC, 2026-11-29): Decky's newest release read from
GitHub, its PluginLoader kept only when it matches the SHA-256 GitHub gives (a wrong one, or one from elsewhere, isn't);
on and off (Steam's debugging switch with it), removed with its plugins kept; Game Mode's session starting Decky as
the user beside Steam and stopping it after; Steam in the image's package list with its 32-bit libraries. Then the
window (demo). Usage: gamemode_app_test.py <kit root>  (not as root; nothing is downloaded: GitHub is played here)"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="gamemode-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

if not WINDOW:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


LOADER = b"#!/bin/sh\necho \"$UNPRIVILEGED_PATH $$\" > \"$HOME/decky-ran\"\nexec sleep 30\n"
DL = "https://github.com/SteamDeckHomebrew/decky-loader/releases/download/v3.1.11/PluginLoader"


class Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def github(digest=None, url=DL, served=LOADER):
    release = {"tag_name": "v3.1.11", "assets": [{"name": "PluginLoader", "size": len(LOADER), "browser_download_url": url,
                                                  "digest": digest if digest is not None else "sha256:" + hashlib.sha256(LOADER).hexdigest()}]}

    def get(u, timeout=30):
        if u.startswith("https://api.github.com/"):
            return Resp(json.dumps(release).encode())
        return Resp(served)
    return get


def model_checks():
    import huginn_gamemode as gm
    rel = gm.latest_decky(github())
    ok("Decky Loader's newest release: its PluginLoader and its SHA-256", rel["tag"] == "v3.1.11" and rel["sha256"] == hashlib.sha256(LOADER).hexdigest())
    for what, get in (("no checksum from GitHub", github(digest="")), ("a download from somewhere else", github(url="https://example.test/PluginLoader"))):
        try:
            gm.latest_decky(get)
            ok(f"…refused: {what}", False)
        except ValueError:
            ok(f"…refused: {what}", True)
    other = home / "elsewhere"
    try:
        gm.install_decky(rel, github(served=b"something else"), other)
        ok("a PluginLoader that doesn't match isn't kept", False)
    except ValueError:
        ok("a PluginLoader that doesn't match isn't kept", not (other / "homebrew/services/PluginLoader").exists()
           and not list((other / "homebrew/services").glob(".*part")))

    steam = home / ".local/share/Steam"
    (steam / "ubuntu12_32").mkdir(parents=True)
    (home / ".steam").mkdir()
    (home / ".steam/steam").symlink_to(steam)
    bindir = home / "bin"
    bindir.mkdir()
    for name, body in (("steam", "#!/bin/sh\nsleep 1\n"), ("gamescope", "#!/bin/sh\n[ \"$1\" = --help ] && { echo '--mangoapp'; exit 0; }\n"
                                                                       "while [ \"$1\" != -- ]; do shift; done; shift; exec \"$@\"\n"),
                       ("dbus-run-session", "#!/bin/sh\nshift; exec \"$@\"\n")):
        (bindir / name).write_text(body)
        (bindir / name).chmod(0o755)
    os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
    m = gm.GameMode(get=github())
    st = m.state
    ok("Steam is there and has been run once; gamescope is there", st["steam"] == "deb" and st["setUp"] and st["gamescope"], st)
    said = []
    m.said.connect(lambda t, bad: said.append((t, bad)))
    m.addDecky()
    for _ in range(100):
        settle(30)
        if m.busy < 0:
            break
    d = m.state["decky"]
    loader = home / "homebrew/services/PluginLoader"
    ok("Add Decky Loader: downloaded, checked, in Decky's own place, on", d["installed"] and d["on"] and d["version"] == "v3.1.11"
       and loader.read_bytes() == LOADER and os.access(loader, os.X_OK), (d, said))
    ok("…and Steam's debugging switch left to Game Mode itself (not on for desktop Steam, A5-M3)", not (steam / ".cef-enable-remote-debugging").exists())
    sess = (KIT / "config/overlay/usr/libexec/huginn-game-session").read_text()
    ok("…which makes it for Game Mode and takes it away when it ends", "touch \"$d/.cef-enable-remote-debugging\"" in sess and "no_debug_port; }" in sess)

    # Game Mode's session: Decky starts beside Steam, as the user, and stops after
    env = dict(os.environ, XDG_RUNTIME_DIR=str(home / "run"), XDG_STATE_HOME=str(home / ".local/state"))
    (home / "run").mkdir()
    session = KIT / "config/overlay/usr/libexec/huginn-game-session"
    r = subprocess.run(["bash", str(session)], env=env, capture_output=True, text=True, timeout=60)
    ran = (home / "decky-ran").read_text().split() if (home / "decky-ran").is_file() else []
    gone = False
    if ran:
        for _ in range(30):
            if not Path(f"/proc/{ran[1]}").exists():
                gone = True
                break
            time.sleep(0.1)
    ok("Game Mode's session starts Decky as you, with its homebrew folder", ran and ran[0] == str(home / "homebrew"), (ran, r.stderr[-400:]))
    ok("…and stops it when Game Mode ends", gone)

    m.setDecky(False)
    ok("Off: Decky doesn't start, and Steam's debugging switch goes", not m.state["decky"]["on"] and not (steam / ".cef-enable-remote-debugging").exists())
    (home / "decky-ran").unlink(missing_ok=True)
    subprocess.run(["bash", str(session)], env=env, capture_output=True, text=True, timeout=60)
    ok("…so Game Mode starts without it", not (home / "decky-ran").exists())
    (home / "homebrew/plugins/CSS Loader").mkdir(parents=True)
    m.removeDecky()
    ok("Remove: PluginLoader goes, the plugins stay", not loader.exists() and (home / "homebrew/plugins/CSS Loader").is_dir() and not m.state["decky"]["installed"])

    lists = (KIT / "config/multiarch.list").read_text()
    build = (KIT / "scripts/build.sh").read_text()
    ok("Steam is in the image, with its 32-bit libraries (and the i386 architecture for them)",
       "\nsteam-installer\n" in lists and "mesa-vulkan-drivers:i386" in lists and "dpkg --add-architecture i386" in build)
    plain = "\n".join(line.split("#")[0] for f in (KIT / "config/package-lists").glob("*.list") for line in f.read_text().splitlines())
    ok("…and kept out of the lists Software Update from before reads (it couldn't add the architecture, and refused the update)",
       ":i386" not in plain and "steam-installer" not in plain)


# ---------------------------------------------------------------- the window (demo)
import huginn_app as ha  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402


def items(item):
    for k in item.childItems():
        yield k
        yield from items(k)


def checks(engine):
    root = engine.rootObjects()[0]
    ctx = qmlContext(root)

    def ev(code):
        x = QQmlExpression(ctx, root, code)
        v = x.evaluate()
        if x.hasError():
            raise RuntimeError(f"{code}: {x.error().toString()}")
        return v[0] if isinstance(v, tuple) else v

    def find(name):
        return next((k for k in items(root.contentItem()) if k.objectName() == name), None)
    settle(500)
    ok("the window: Switch to Game Mode, ready", find("switchNow").property("enabled") is True)
    ok("…Decky Loader offered", find("addDecky").property("visible") is True and find("deckyOn").property("visible") is False)
    ev("Backend.addDecky()")
    settle(150)
    ok("…added: on, with its switch", find("deckyOn").property("visible") is True and find("deckyOn").property("on") is True)
    ok("no QML complaints", not heard, heard[:4])
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("the window checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


heard = []


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        self.warnings.connect(lambda ws: heard.extend(w.toString() for w in ws if "propagateSize" not in w.toString()))
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


if not WINDOW:
    model_checks()
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = int(last.split()[0]), int(last.split()[2])
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 18 else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "gamemode", "--demo", "--shot", str(home / "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
