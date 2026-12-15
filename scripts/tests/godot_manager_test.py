#!/usr/bin/env python3
"""Godot Manager (asked for in testing on the PC, 2026-11-29): Godot's releases read from its archive (stable and
previews, standard and .NET, this processor's), a version downloaded and checked against Godot's SHA-512 sums before
it's kept (a wrong one, a stopped one or a zip that reaches outside its folder leaves nothing), each version in the app
list and the default as the godot command, export templates where Godot looks, projects opened in the version they
were made with, and Code finding the same Godot. Then the window (demo).
Usage: godot_manager_test.py <kit root>  (not as root; nothing is downloaded: GitHub is played by the test)"""
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="godot-mgr-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/.local/share", XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402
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


def staging_files(folder: Path) -> list:
    return [path for path in folder.glob(".*") if not (path.name.endswith(".install.lock") and path.is_file())]


def zipped(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


EDITOR43 = zipped({"Godot_v4.3-stable_linux.x86_64": b"\x7fELF godot 4.3"})
MONO43 = zipped({"Godot_v4.3-stable_mono_linux_x86_64/Godot_v4.3-stable_mono_linux.x86_64": b"\x7fELF godot 4.3 mono",
                 "Godot_v4.3-stable_mono_linux_x86_64/GodotSharp/Api/GodotSharp.dll": b"MZ"})
EDITOR44 = zipped({"Godot_v4.4-stable_linux.x86_64": b"\x7fELF godot 4.4"})
TEMPLATES43 = zipped({"templates/version.txt": b"4.3.stable\n", "templates/linux_release.x86_64": b"\x7fELF"})
SLIP = zipped({"../../escaped": b"no"})


def sums(files: dict) -> bytes:
    return "".join(f"{hashlib.sha512(d).hexdigest()}  {n}\n" for n, d in files.items()).encode()


SERVED = {
    "https://example.test/4.3/SHA512-SUMS.txt": sums({"Godot_v4.3-stable_linux.x86_64.zip": EDITOR43, "Godot_v4.3-stable_mono_linux_x86_64.zip": MONO43,
                                                      "Godot_v4.3-stable_export_templates.tpz": TEMPLATES43}),
    "https://example.test/4.3/e.zip": EDITOR43, "https://example.test/4.3/m.zip": MONO43, "https://example.test/4.3/t.tpz": TEMPLATES43,
    "https://example.test/4.4/SHA512-SUMS.txt": sums({"Godot_v4.4-stable_linux.x86_64.zip": EDITOR44 + b"tampered"}),
    "https://example.test/4.4/e.zip": EDITOR44,
    "https://example.test/4.5/SHA512-SUMS.txt": sums({"Godot_v4.5-beta1_linux.x86_64.zip": SLIP}),
    "https://example.test/4.5/e.zip": SLIP,
}


def asset(name, url, size=1000):
    return {"name": name, "browser_download_url": url, "size": size}


GITHUB = [
    {"tag_name": "4.5-beta1", "published_at": "2026-11-01T00:00:00Z", "assets": [asset("SHA512-SUMS.txt", "https://example.test/4.5/SHA512-SUMS.txt"),
                                                                                  asset("Godot_v4.5-beta1_linux.x86_64.zip", "https://example.test/4.5/e.zip")]},
    {"tag_name": "4.4-stable", "published_at": "2026-06-01T00:00:00Z", "assets": [asset("SHA512-SUMS.txt", "https://example.test/4.4/SHA512-SUMS.txt"),
                                                                                   asset("Godot_v4.4-stable_linux.x86_64.zip", "https://example.test/4.4/e.zip")]},
    {"tag_name": "4.3-stable", "published_at": "2025-08-15T00:00:00Z", "assets": [
        asset("SHA512-SUMS.txt", "https://example.test/4.3/SHA512-SUMS.txt"), asset("Godot_v4.3-stable_linux.x86_64.zip", "https://example.test/4.3/e.zip"),
        asset("Godot_v4.3-stable_linux.arm64.zip", "https://example.test/4.3/a.zip"),
        asset("Godot_v4.3-stable_mono_linux_x86_64.zip", "https://example.test/4.3/m.zip"),
        asset("Godot_v4.3-stable_export_templates.tpz", "https://example.test/4.3/t.tpz"), asset("Godot_v4.3-stable_windows.exe.zip", "x")]},
    {"tag_name": "3.6-stable", "published_at": "2024-09-09T00:00:00Z", "assets": [asset("SHA512-SUMS.txt", "https://example.test/3.6/SHA512-SUMS.txt"),
                                                                                   asset("Godot_v3.6-stable_x11.64.zip", "https://example.test/3.6/e.zip"),
                                                                                   asset("Godot_v3.6-stable_mono_x11_64.zip", "https://example.test/3.6/m.zip")]},
    {"tag_name": "4.2-stable", "published_at": "2024-01-01T00:00:00Z", "assets": [asset("Godot_v4.2-stable_linux.x86_64.zip", "x")]},   # no sums
    {"tag_name": "not-a-version", "assets": []},
]


class Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def fake_get(url, timeout=30):
    if url.startswith("https://api.github.com/"):
        return Resp(json.dumps(GITHUB if url.endswith("&page=1") else []).encode())
    if url not in SERVED:
        raise OSError("not found")
    return Resp(SERVED[url])


def model_checks():
    from forge_core import godot as g
    from forge_qml.godot_qt import GodotManager
    ok("tags read: 4.3-stable, 4.4.1-stable, 4.5-rc2, 4.5-dev3", g.version_name("4.3-stable") == "4.3" and g.version_name("4.4.1-stable") == "4.4.1"
       and g.version_name("4.5-rc2") == "4.5 RC 2" and g.version_name("4.5-dev3") == "4.5 dev 3" and g.parse_tag("x") is None)
    rel = g.parse_releases(GITHUB, "x86_64")
    ok("releases: newest first, those without checksums or a Linux editor left out", [r["tag"] for r in rel] == ["4.5-beta1", "4.4-stable", "4.3-stable", "3.6-stable"],
       [r["tag"] for r in rel])
    r43 = next(r for r in rel if r["tag"] == "4.3-stable")
    ok("…standard and .NET editors, and export templates, for this processor", r43["editions"]["standard"]["file"] == "Godot_v4.3-stable_linux.x86_64.zip"
       and r43["editions"]["dotnet"]["file"] == "Godot_v4.3-stable_mono_linux_x86_64.zip" and r43["templates"]["standard"]["file"].endswith(".tpz"))
    ok("…Godot 3's names too", g.parse_releases(GITHUB, "x86_64")[3]["editions"]["dotnet"]["file"] == "Godot_v3.6-stable_mono_x11_64.zip")
    arm = g.parse_releases(GITHUB, "arm64")
    ok("…and an ARM computer gets ARM builds (or none)", [r["tag"] for r in arm] == ["4.3-stable"] and arm[0]["editions"]["standard"]["file"].endswith("arm64.zip")
       and "dotnet" not in arm[0]["editions"])

    m = GodotManager(get=fake_get)
    for _ in range(30):
        settle(50)
        if not m.listing:
            break
    ok("the list from Godot's archive (stable ones; previews when asked for)", [r["tag"] for r in m.releases] == ["4.4-stable", "4.3-stable", "3.6-stable"])
    m.setShowPreviews(True)
    ok("…previews shown", m.releases[0]["tag"] == "4.5-beta1")

    def run(job, start):
        start()
        for _ in range(100):
            settle(30)
            if job not in m._jobs:
                return
    said = []
    m.said.connect(lambda t, bad: said.append((t, bad)))
    run("4.3-stable", lambda: m.install("4.3-stable", "standard"))
    have = g.installed()
    ok("Godot 4.3 downloaded, checked and kept", [v["id"] for v in have] == ["4.3-stable"] and os.access(have[0]["bin"], os.X_OK)
       and Path(have[0]["bin"]).read_bytes() == b"\x7fELF godot 4.3", (have, said))
    p = g.places()
    entry = p["apps"] / "huginn-godot-4.3-stable.desktop"
    ok("…in the app list", entry.is_file() and "Name=Godot 4.3\n" in entry.read_text() and f'Exec="{have[0]["bin"]}"' in entry.read_text())
    ok("…and the godot command runs it", (p["bin"] / "godot").resolve() == Path(have[0]["bin"]).resolve()
       and (p["bin"] / "godot4").resolve() == Path(have[0]["bin"]).resolve())
    run("4.3-stable-dotnet", lambda: m.install("4.3-stable", "dotnet"))
    net = next((v for v in g.installed() if v["edition"] == "dotnet"), None)
    ok(".NET: the editor found inside its folder, GodotSharp beside it", net and net["bin"].endswith("Godot_v4.3-stable_mono_linux.x86_64")
       and (Path(net["folder"]) / "Godot_v4.3-stable_mono_linux_x86_64/GodotSharp/Api/GodotSharp.dll").is_file())
    said.clear()
    run("4.4-stable", lambda: m.install("4.4-stable", "standard"))
    ok("a download that doesn't match its checksum isn't kept", not any(v["tag"] == "4.4-stable" for v in g.installed()) and said and said[-1][1]
       and "checksum" in said[-1][0] and not staging_files(p["home"]), said)
    said.clear()
    run("4.5-beta1", lambda: m.install("4.5-beta1", "standard"))
    ok("a zip reaching outside its folder isn't unpacked", not (Path(home) / ".local/share/escaped").exists() and not (Path(home) / "escaped").exists()
       and said and "outside" in said[-1][0], said)
    # stopping: a slow download stopped halfway leaves nothing
    gate = threading.Event()

    class Slow(Resp):
        def read(self, n=-1):
            gate.wait(2)
            return super().read(1024)
    orig = m._get
    m._get = lambda url, t=30: Slow(SERVED[url]) if url.endswith("e.zip") else orig(url, t)
    m.remove("4.3-stable")
    m.install("4.3-stable", "standard")
    settle(100)
    m.cancel("4.3-stable")
    gate.set()
    for _ in range(100):
        settle(30)
        if "4.3-stable" not in m._jobs:
            break
    m._get = orig
    ok("a download stopped halfway leaves no staging files", not any(v["id"] == "4.3-stable" for v in g.installed()) and not staging_files(p["home"]))
    ok("…and removing took it off the app list", not entry.exists())
    run("4.3-stable", lambda: m.install("4.3-stable", "standard"))

    # export templates, where Godot looks for them
    run("templates:4.3-stable", lambda: m.installTemplates("4.3-stable"))
    ok("export templates in Godot's own folder for them", (p["templates"] / "4.3.stable" / "linux_release.x86_64").is_file()
       and next(v for v in m.installedList if v["id"] == "4.3-stable")["templates"])

    # projects: the Godot each was made with
    def project(name, features, cs=False, cfgv=5):
        d = Path(home) / "Godot" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "project.godot").write_text(f'config_version={cfgv}\n\n[application]\n\nconfig/name="{name}"\n'
                                         + (f'config/features=PackedStringArray({features})\n' if features else "") + 'config/icon="res://icon.svg"\n')
        (d / "icon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        if cs:
            (d / f"{name}.csproj").write_text("<Project/>")
        return d
    a = project("Lantern", '"4.3", "Forward Plus"')
    b = project("Tide", '"4.3", "C#", "Forward Plus"', cs=True)
    c = project("Older", '"4.2", "Mobile"')
    d = project("Jam", "", cfgv=4)
    (p["projects"].parent).mkdir(parents=True, exist_ok=True)
    p["projects"].write_text(f"[{a}]\n\nfavorite=false\n\n[{b}]\n\nfavorite=true\n")
    m.addProject(str(c))
    m.addProject(str(d / "project.godot"))
    rows = {r["name"]: r for r in m.projects}
    ok("projects: Godot's own list and ones added here, with their icons", set(rows) == {"Lantern", "Tide", "Older", "Jam"} and rows["Lantern"]["icon"].endswith("icon.svg"))
    ok("…a 4.3 project opens in 4.3, a C# one in .NET, a 4.2 one in the nearest newer",
       rows["Lantern"]["opensWith"] == "4.3-stable" and rows["Tide"]["opensWith"] == "4.3-stable-dotnet" and rows["Older"]["opensWith"] == "4.3-stable")
    ok("…and a Godot 3 project says it needs Godot 3", rows["Jam"]["opensWith"] == "" and rows["Jam"]["godotVersion"] == "3")
    started = []
    m._start = lambda argv: started.append(argv) or True
    m.openProject(str(a))
    std43 = next(v for v in g.installed() if v["id"] == "4.3-stable")
    ok("Open: the editor on that project", started and started[-1] == [std43["bin"], "--editor", "--path", str(a)], started)
    m.forgetProject(str(a))
    ok("Take Off This List (the folder stays)", "Lantern" not in {r["name"] for r in m.projects} and a.is_dir())
    from forge_core import build as hb
    import shlex
    ok("Code opens a Godot project with the same Godot (a C# one with .NET)", shlex.split(hb.godot_command(b)) == [net["bin"]]
       and shlex.split(hb.godot_command(a)) == [std43["bin"]], hb.godot_command(b))
    # the default, and a godot command that isn't ours
    m.makeDefault("4.3-stable-dotnet")
    ok("Make Default: the godot command follows", (p["bin"] / "godot").resolve() == Path(net["bin"]).resolve()
       and next(v for v in m.installedList if v["id"] == "4.3-stable-dotnet")["isDefault"])
    (p["bin"] / "godot").unlink()
    (p["bin"] / "godot").write_text("#!/bin/sh\n# someone's own\n")
    m.makeDefault("4.3-stable")
    ok("…a godot command you made yourself is left alone", (p["bin"] / "godot").read_text().startswith("#!/bin/sh"))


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
    rows = json.loads(ev("JSON.stringify(Backend.projects.map(function (p) { return [p.name, p.opensWithName] }))"))
    ok("the window: projects, each saying which Godot it opens in", rows == [["Lantern Keeper", "Godot 4.4.1"], ["Tide Pool", ""], ["Old Jam Game", "Godot 3.6.1"]], rows)
    ev("page = 'download'")
    settle(150)
    ok("Download: the releases, stable ones", find("release-4.4.1-stable") is not None and find("release-4.5-beta3") is None and find("download").property("visible"))
    ev("Backend.install('4.3-stable', 'dotnet')")
    settle(150)
    rows = json.loads(ev("JSON.stringify(Backend.projects.map(function (p) { return [p.name, p.opensWithName] }))"))
    ok("…getting .NET 4.3: the C# project can open now", rows[1] == ["Tide Pool", "Godot 4.3 .NET"], rows)
    ev("page = 'installed'")
    settle(150)
    ok("Installed: each version, one the default", find("installed-4.3-stable-dotnet") is not None
       and json.loads(ev("JSON.stringify(Backend.installedList.filter(function (v) { return v.isDefault }).length)")) == 1)
    ev("menuFor = Backend.projects[0]")
    settle(100)
    ok("a project's Open With… lists the versions of its Godot", find("openWith").property("visible"))
    ev("menuFor = null")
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
    import subprocess
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = int(last.split()[0]), int(last.split()[2])
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 30 else 0)
QCoreApplication.setApplicationName("huginn-godot")
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "godot", "--demo", "--shot", os.path.join(home, "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
