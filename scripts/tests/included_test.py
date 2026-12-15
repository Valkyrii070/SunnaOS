#!/usr/bin/env python3
"""Huginn's included apps left out when installing (apps/huginn_included.py), and the Internet step's Wi‑Fi carried
to the installed system: the list and its packages, hiding and bringing back on a made-up root, the install engine
leaving them out (apt answered by a stand-in), Software Update not bringing their packages back, the sign-in screen
without Game Mode when Valhalla is out, the shell and Files treating the hidden launchers as gone, and the App Store's
Add back (demo). Nothing here touches the real system.
Usage: included_test.py <kit root>   (never as root)"""
import json, os, sys, tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="included-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"), QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import huginn_included as inc  # noqa: E402

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)

# ================================================================================ the list
ok("every included app has a launcher in the image", all((KIT / "config/overlay/usr/share/applications" / n).is_file()
                                                       for k in inc.APPS for n in inc.launchers(k)), [n for k in inc.APPS for n in inc.launchers(k) if not (KIT / "config/overlay/usr/share/applications" / n).is_file()])
import huginn_app as ha  # noqa: E402
ok("…and is one of huginn_app's apps", all(k in ha.APPS for k in inc.APPS))
ok("Sunna itself is never offered (Files, Settings, the App Store, Mail…)", not {"files", "settings", "store", "mail", "terminal", "help", "installer"} & set(inc.APPS))
lists = set()
for f in list((KIT / "config/package-lists").glob("*.list")) + [KIT / "config/multiarch.list"]:
    for line in f.read_text().splitlines():
        w = line.split("#", 1)[0].split()
        if w:
            lists.add(w[0])
ok("each package it may remove is one the image installs", set(inc.PACKAGES) <= lists, set(inc.PACKAGES) - lists)
ok("…and each user of a package is an app here", all(set(u) <= set(inc.APPS) for u in inc.PACKAGES.values()))
ok("clean: known apps, once, in order", inc.clean(["tempo", "files", "clips", "tempo", 3]) == ["clips", "tempo"])
ok("Valhalla out alone keeps Steam (Forge's game testing uses it)", "steam-installer" not in inc.packages_out(["games"]) and inc.packages_out(["games"]) == [])
ok("…with Forge out too, Steam and its 32-bit libraries go", {"steam-installer", "libvulkan1:i386", "gamescope", "mangohud"} <= set(inc.packages_out(["games", "code"])))
ok("Tempo out: its plugins and SciPy, nothing of Clips'", "calf-plugins" in inc.packages_out(["tempo"]) and "python3-scipy" in inc.packages_out(["tempo"])
   and "melt" not in inc.packages_out(["tempo"]))
ok("an app with nothing of its own (Writer) removes no package", inc.packages_out(["writer"]) == [])
ok("bringing Valhalla back asks for Steam again", "steam-installer" in inc.packages_for("games"))

# ================================================================================ on a made-up system
root = home / "root"
(root / "usr/share/applications").mkdir(parents=True)
inc.hide(root, ["games", "tempo", "files"])
inc.save(root, ["games", "tempo", "files"])
ok("hidden: an entry of the same name that says Hidden, for each launcher (Valhalla's Game Mode too)",
   all("Hidden=true" in (root / inc.OVERRIDES / n).read_text() for n in ("huginn-games.desktop", "huginn-gamemode.desktop", "huginn-tempo.desktop"))
   and not (root / inc.OVERRIDES / "huginn-files.desktop").exists())
ok("…the list kept, only real apps", inc.left_out(root) == ["tempo", "games"] and json.loads((root / inc.LEFT_OUT).read_text()) == {"apps": ["tempo", "games"]})
ok("…their packages kept out of updates", inc.kept_out_packages(root) == set(inc.packages_out(["tempo", "games"])))
(root / inc.LEFT_OUT).write_text("{not json")
ok("a damaged list is nothing left out (not a crash)", inc.left_out(root) == [] and inc.kept_out_packages(root) == set())
inc.save(root, ["tempo", "games"])
(root / inc.OVERRIDES / "huginn-clips.desktop").write_text("[Desktop Entry]\nName=Mine\nExec=clips\n")
inc.show(root, "clips")
ok("show takes away only what it wrote (a person's own entry stays)", (root / inc.OVERRIDES / "huginn-clips.desktop").exists())

# Add back, as root would: apt answered by a stand-in
calls = []
def runner(fail=False):
    class R:
        def __init__(self, code=0, out=""):
            self.returncode, self.stdout, self.stderr = code, out, ""
    def run(argv, timeout=0):
        calls.append(argv)
        if argv[:2] == ["dpkg", "--print-foreign-architectures"]:
            return R(0, "")
        if argv[:2] == ["apt-get", "install"] and fail:
            return R(100, "E: Unable to fetch some archives")
        return R()
    return run
said = []
code = inc.add("games", runner(fail=True), root=root, log=said.append)
ok("Add back offline: nothing changes, and it says why", code == 1 and inc.is_hidden(root, "games") and "games" in inc.left_out(root) and "online" in said[-1], said)
calls.clear()
code = inc.add("games", runner(), root=root, log=said.append)
ok("Add back: the 32-bit architecture, Steam, then the launcher", code == 0 and ["dpkg", "--add-architecture", "i386"] in calls
   and any(c[:2] == ["apt-get", "install"] and "steam-installer" in c for c in calls) and not inc.is_hidden(root, "games")
   and not (root / inc.OVERRIDES / "huginn-gamemode.desktop").exists() and inc.left_out(root) == ["tempo"], calls)
ok("…an app that isn't one is refused", inc.add("files", runner(), root=root, log=said.append) == 2)
calls.clear()
inc.add("writer", runner(), root=root, log=said.append)
ok("…one with no packages of its own just comes back", not any(c[:1] == ["apt-get"] for c in calls))

# ================================================================================ apt's answers
ok("apt's simulated removals read", inc.removed_by("Reading…\nPurg melt [7.22]\nRemv libmlt7 [7.22]\nPurg libvulkan1:i386 [1.3]\n") == ["melt", "libmlt7", "libvulkan1:i386"])
def simulate_with(reverse):
    def sim(pkgs):
        if any(p == "unknown" for p in pkgs):
            return False, []
        gone = list(pkgs) + [r for p in pkgs for r in reverse.get(p, [])]
        return True, gone
    return sim
ok("removable: all of them when apt takes nothing else", inc.removable(["clips"], simulate_with({})) == inc.packages_out(["clips"]))
ok("…one whose removal would take another package with it stays", "frei0r-plugins" not in inc.removable(["clips"], simulate_with({"frei0r-plugins": ["someones-editor"]}))
   and "melt" in inc.removable(["clips"], simulate_with({"frei0r-plugins": ["someones-editor"]})))

# ================================================================================ the install engine
import huginn_install_engine as eng  # noqa: E402
target = home / "target"
(target / "usr/share/applications").mkdir(parents=True)
ran = []
def fake_run(self, cmd, stdin=None, chroot=False, check=True, timeout=3600, secrets=None):
    ran.append(cmd)
    if cmd[:3] == ["apt-get", "-s", "purge"]:
        return "\n".join(f"Purg {p} [1]" for p in cmd[3:] if p != "x42-plugins") + "\n"
    if cmd[:3] == ["apt-get", "-s", "autoremove"]:
        after = any(c[:3] == ["apt-get", "-y", "purge"] for c in ran)
        return "Remv old-leftover [1]\n" + ("Remv libfluidsynth3 [2]\nRemv python3-numpy [1]\n" if after else "")
    if cmd[:1] == ["dpkg-query"]:
        return "bash installed\nlibc6:i386 installed\nfluidsynth installed\n"
    return ""
eng.Engine.run = fake_run
e = eng.Engine({"apps": {"leaveOut": ["tempo", "nonsense"]}}, emit=lambda d: None, target=target, log=home / "engine.log")
e.leave_out()
purges = [c for c in ran if c[:3] == ["apt-get", "-y", "purge"]]
ok("the engine hides Tempo and keeps the list", inc.is_hidden(target, "tempo") and inc.left_out(target) == ["tempo"])
ok("…removes the packages apt can take alone", purges and set(purges[0][3:]) == set(inc.packages_out(["tempo"])) - {"x42-plugins"}, purges)
ok("…and the log counts what really went, not what was planned (fluidsynth stayed)", str(len(set(inc.packages_out(["tempo"])) - {"x42-plugins", "fluidsynth"})) + " of their own packages removed" in e.lines[-1], e.lines[-1])
ok("…then what only they needed, never a library Sunna's apps load, nor what was already spare",
   len(purges) == 2 and purges[1][3:] == ["libfluidsynth3"], purges)
ok("…the 32-bit architecture stays while something of it is installed", not any(c[:2] == ["dpkg", "--remove-architecture"] for c in ran))
ran.clear()
e = eng.Engine({"apps": {}}, emit=lambda d: None, target=home / "t2", log=home / "engine.log")
e.leave_out()
ok("nothing left out: nothing run, nothing written", ran == [] and not (home / "t2" / inc.LEFT_OUT).exists())

# the Wi‑Fi joined in the Installer, on the installed system
live = home / "live"
nm = live / "etc/NetworkManager/system-connections"
nm.mkdir(parents=True)
(nm / "Valhalla.nmconnection").write_text("[connection]\nid=Valhalla\ntype=wifi\npermissions=user:huginn;\n\n[wifi]\nmode=infrastructure\nssid=Valhalla\n\n"
                                          "[wifi-security]\nkey-mgmt=wpa-psk\npsk=huginn-test-only\n")
(nm / "Cafe.nmconnection").write_text("[connection]\nid=Cafe\ntype=wifi\n\n[wifi]\nssid=Cafe\n")
os.symlink(nm / "Valhalla.nmconnection", nm / "Sneaky.nmconnection")
eng.Engine.LIVE = live
e = eng.Engine({"network": {"wifi": "Valhalla"}}, emit=lambda d: None, target=target, log=home / "engine.log")
e.carry_wifi()
got = target / "etc/NetworkManager/system-connections/Valhalla.nmconnection"
ok("the joined Wi‑Fi is on the installed system, its own only, the live person's limit taken off",
   got.is_file() and (got.stat().st_mode & 0o777) == 0o600 and "psk=huginn-test-only" in got.read_text() and "permissions" not in got.read_text()
   and sorted(p.name for p in got.parent.iterdir()) == ["Valhalla.nmconnection"])
(nm / "Agent.nmconnection").write_text("[connection]\nid=Agent\ntype=wifi\n\n[wifi]\nssid=Agent\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk-flags=1\n\n[ipv4]\nmethod=auto\n")
e = eng.Engine({"network": {"wifi": "Agent", "password": "huginn-test-only"}}, emit=lambda d: None, target=home / "t4", log=home / "engine.log")
e.carry_wifi()
got = (home / "t4/etc/NetworkManager/system-connections/Agent.nmconnection").read_text()
ok("…a profile whose password the live session kept elsewhere gets the one typed in the Installer: nothing to type again",
   eng.nm_value(got, "wifi-security", "psk") == "huginn-test-only" and eng.nm_value(got, "wifi-security", "psk-flags") is None and "[ipv4]" in got, got)
ok("…and the password never reaches the log", "huginn-test-only" not in "\n".join(e.lines))
e = eng.Engine({"network": {"wifi": "Elsewhere 5G", "password": "pa\\ss word"}}, emit=lambda d: None, target=home / "t3", log=home / "engine.log")
e.carry_wifi()
new = list((home / "t3/etc/NetworkManager/system-connections").glob("*.nmconnection"))
txt = new[0].read_text() if new else ""
ok("…no profile on the live system: a new one from the name and password", len(new) == 1 and (new[0].stat().st_mode & 0o777) == 0o600
   and eng.nm_value(txt, "wifi", "ssid") == "Elsewhere 5G" and eng.nm_value(txt, "wifi-security", "psk") == "pa\\\\ss word"
   and eng.nm_value(txt, "connection", "type") == "wifi", txt)
odd = eng.wifi_profile("Café;net")
ok("…a name a key file treats specially is kept as its bytes; an open network has no password part",
   eng.nm_value(odd, "wifi", "ssid") == "67;97;102;195;169;59;110;101;116;" and "[wifi-security]" not in odd)

(nm / "Bytes.nmconnection").write_text("[connection]\nid=Café;\ntype=wifi\n\n[wifi]\nssid=67;97;102;195;169;59;\n\n[wifi-security]\nkey-mgmt=sae\npsk=huginn-test-only\n")
e = eng.Engine({"network": {"wifi": "Café;", "security": "WPA3"}}, emit=lambda d: None, target=home / "t5", log=home / "engine.log")
e.carry_wifi()
got = home / "t5/etc/NetworkManager/system-connections/Bytes.nmconnection"
ok("a name NetworkManager keeps as bytes is found, and its own profile (WPA3) carried, not a WPA2 stand-in",
   got.is_file() and eng.nm_value(got.read_text(), "wifi-security", "key-mgmt") == "sae", e.lines[-1:])
for n, (pw, when) in enumerate((("old-password", 1000), ("new-password", 2000))):
    f = nm / f"Twice{n}.nmconnection"
    f.write_text(f"[connection]\nid=Twice\ntype=wifi\n\n[wifi]\nssid=Twice\n\n[wifi-security]\nkey-mgmt=wpa-psk\npsk={pw}\n")
    os.utime(f, (when, when))
e = eng.Engine({"network": {"wifi": "Twice"}}, emit=lambda d: None, target=home / "t6", log=home / "engine.log")
e.carry_wifi()
got = list((home / "t6/etc/NetworkManager/system-connections").glob("*"))
ok("…two profiles for one network: the newest (the one just joined), not the first by name", len(got) == 1 and "psk=new-password" in got[0].read_text())
(nm / "Work.nmconnection").write_text("[connection]\nid=Work\ntype=wifi\n\n[wifi]\nssid=Work\n\n[wifi-security]\nkey-mgmt=wpa-eap\n\n"
                                      "[802-1x]\neap=peap;\nidentity=astrid\nca-cert=/home/huginn/ca.pem\n")
e = eng.Engine({"network": {"wifi": "Work"}}, emit=lambda d: None, target=home / "t7", log=home / "engine.log")
e.carry_wifi()
ok("…an enterprise (802.1X) network isn't carried, its certificates staying behind: it's joined again", not (home / "t7/etc").exists() and "802.1X" in e.lines[-1])
def fallback(net):
    t = home / ("fb" + str(abs(hash(json.dumps(net, sort_keys=True)))))
    e = eng.Engine({"network": net}, emit=lambda d: None, target=t, log=home / "engine.log")
    e.carry_wifi()
    got = list((t / "etc/NetworkManager/system-connections").glob("*")) if (t / "etc").exists() else []
    return got[0].read_text() if got else None
wpa3 = fallback({"wifi": "Newer", "password": "huginn-test-only", "security": "WPA3"})
ok("no profile to copy: a WPA3-only network is written as WPA3 (sae), not WPA2", wpa3 is not None and eng.nm_value(wpa3, "wifi-security", "key-mgmt") == "sae", wpa3)
ok("…a WPA2-and-3 network as WPA2, which it takes", eng.nm_value(fallback({"wifi": "Both", "password": "huginn-test-only", "security": "WPA2 WPA3"}) or "", "wifi-security", "key-mgmt") == "wpa-psk")
ok("…a secured network whose password isn't known is never written as an open one", fallback({"wifi": "Locked", "security": "WPA2"}) is None)
ok("…an enterprise one isn't written at all", fallback({"wifi": "Corp", "password": "huginn-test-only", "security": "WPA2 802.1X"}) is None)
op = fallback({"wifi": "Library guest", "security": ""})
ok("…an open network is written open", op is not None and "[wifi-security]" not in op)
(home / "t8/etc/NetworkManager/system-connections").mkdir(parents=True)
os.symlink("/nowhere", home / "t8/etc/NetworkManager/system-connections/huginn-Odd.nmconnection")
e = eng.Engine({"network": {"wifi": "Odd", "password": "huginn-test-only", "security": "WPA2"}}, emit=lambda d: None, target=home / "t8", log=home / "engine.log")
try:
    e.carry_wifi()
    raised = False
except OSError:
    raised = True
ok("…something in the way at the destination is logged, never the whole installation stopped", not raised and "couldn't be carried over" in e.lines[-1], e.lines[-1:])
base = {"mode": "erase", "disk": "/dev/sdb", "user": {"name": "astrid", "password": "huginn-test-only"}}
ok("plan checks: a password needs its network; a WPA password is 8 to 63 characters; WPA3 takes a shorter one",
   eng.check_plan(dict(base, network={"password": "huginn-test-only"})) != []
   and eng.check_plan(dict(base, network={"wifi": "X", "password": "short", "security": "WPA2"})) != []
   and eng.check_plan(dict(base, network={"wifi": "X", "password": "short", "security": "WPA3"})) == []
   and eng.check_plan(dict(base, network={"wifi": "X", "password": "huginn-test-only", "security": "WPA2; rm"})) != [])
ok("GLib keeps a ; inside a password as itself, and the edges' spaces are escaped", eng.nm_escape("p;w") == "p;w" and eng.nm_escape(" x ") == "\\sx\\s")

# ================================================================================ Godot: fetched while installing, or at the first start
import hashlib, io, urllib.error, zipfile, socket  # noqa: E401,E402
from forge_core import godot as hg  # noqa: E402
from forge_qml.godot_qt import GodotManager  # noqa: E402
blob = io.BytesIO()
with zipfile.ZipFile(blob, "w") as z:
    z.writestr("Godot_v4.4.1-stable_linux.x86_64", b"#!/bin/sh\necho godot\n")
blob = blob.getvalue()
listing = json.dumps([{"tag_name": "4.5-beta3", "assets": [{"name": "SHA512-SUMS.txt", "browser_download_url": "https://x/b/sums"},
                                                           {"name": "Godot_v4.5-beta3_linux.x86_64.zip", "browser_download_url": "https://x/b/e.zip"}]},
                      {"tag_name": "4.4.1-stable", "assets": [{"name": "SHA512-SUMS.txt", "browser_download_url": "https://x/s/sums"},
                                                              {"name": "Godot_v4.4.1-stable_linux.x86_64.zip", "browser_download_url": "https://x/s/e.zip"}]}]).encode()
class Resp(io.BytesIO):
    headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): self.close()
asked = []
def fake_get(url, timeout=30):
    asked.append(url)
    if "releases" in url:
        return Resp(listing)
    if url.endswith("sums"):
        return Resp(f"{hashlib.sha512(blob).hexdigest()}  Godot_v4.4.1-stable_linux.x86_64.zip\n".encode())
    return Resp(blob)
gp = {k: v for k, v in hg.places().items()}
gp = dict(gp, home=home / "g/data/huginn/godot", apps=home / "g/data/applications", bin=home / "g/bin", config=home / "g/godot.json")
if hg.arch() == "x86_64":
    vid = hg.fetch_newest(gp, get=fake_get, log=lambda t: None)
    ok("the newest stable Godot (not a preview), checked and unpacked, with its launcher and command", vid == hg.ident("4.4.1-stable", "standard")
       and [v["id"] for v in hg.installed(gp["home"])] == [vid] and any(gp["apps"].glob("huginn-godot-*.desktop")) and (gp["bin"] / "godot").is_symlink()
       and not any("4.5-beta3/e.zip" in u for u in asked))
    asked.clear()
    ok("…once it's there, nothing is fetched again (the first start only puts its launcher in place)", hg.fetch_newest(gp, get=fake_get, log=lambda t: None) == vid and not asked)
def offline_get(url, timeout=30):
    raise urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))
ok("offline in plain words", hg.net_words(urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))) == (True, "This computer isn't online.")
   and hg.net_words(urllib.error.HTTPError("u", 403, "rate limited", {}, None))[0] is False and "limiting" in hg.net_words(urllib.error.HTTPError("u", 403, "x", {}, None))[1])
os.environ["XDG_DATA_HOME"] = str(home / "g2")
r = __import__("subprocess").run([sys.executable, "-c", "import sys, urllib.error, socket; sys.path[:0]=[sys.argv[1]]; from forge_core import godot as hg;"
                                  "hg._get=lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError(socket.gaierror(-3, 'x')));"
                                  "sys.exit(hg.fetch_main([]))", str(KIT / "apps")], capture_output=True, text=True)
ok("…the first start's fetch says it plainly and asks to be tried again (75)", r.returncode == 75 and "isn't online" in r.stderr, (r.returncode, r.stderr))

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication([])
gm = GodotManager(False, get=offline_get)
import time  # noqa: E402
until = time.time() + 10
while gm.listing and time.time() < until:
    QCoreApplication.processEvents()
    time.sleep(0.02)
ok("Godot Manager offline: plain words, not the system's error, and it looks again by itself", gm.offline and "isn't online" in gm.listProblem
   and "Errno" not in gm.listProblem and gm._retry.isActive(), gm.listProblem)

# the engine: fetched while installing (as nobody), moved into the person's folder
import subprocess as sp  # noqa: E402
calls2 = []
real_run = sp.run
def engine_sp_run(argv, **kw):
    calls2.append(argv)
    if argv[:2] == ["getent", "hosts"]:
        return sp.CompletedProcess(argv, 0, "", "")
    if argv[:1] == ["setpriv"]:
        into = Path(argv[argv.index("--into") + 1])
        (into / "huginn/godot/4.4.1-stable/").mkdir(parents=True)
        (into / "huginn/godot/4.4.1-stable/huginn-godot.json").write_text("{}")
        return sp.CompletedProcess(argv, 0, "Godot 4.4.1 is installed.", "")
    return real_run(argv, **kw)
eng.subprocess.run = engine_sp_run
os_chown = eng.os.chown
eng.os.chown = lambda *a, **k: None                              # (not root here: the folder can't be given to nobody)
ran.clear()
tg = home / "tg"
(tg / "var/tmp").mkdir(parents=True)
e = eng.Engine({"user": {"name": "astrid"}, "apps": {"gamedev": True}}, emit=lambda d: None, target=tg, log=home / "engine.log")
e.godot()
sp_call = next(c for c in calls2 if c[:1] == ["setpriv"])
ok("the installer gets Godot while online: as nobody, into a folder of its own, then the person's", sp_call[:4] == ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"]
   and (tg / "home/astrid/.local/share/huginn/godot/4.4.1-stable/huginn-godot.json").is_file() and not list((tg / "var/tmp").iterdir())
   and ["chown", "-R", "astrid:astrid", "/home/astrid/.local"] in ran and e.p["apps"].get("godotHere") is True
   and eng.first_start_tasks(e.p)["godot"] == "here")
calls2.clear()
e = eng.Engine({"user": {"name": "astrid"}, "apps": {"gamedev": False}}, emit=lambda d: None, target=tg, log=home / "engine.log")
e.godot()
ok("…and not when game development wasn't chosen", calls2 == [])
eng.subprocess.run = lambda argv, **kw: sp.CompletedProcess(argv, 2, "", "") if argv[:2] == ["getent", "hosts"] else real_run(argv, **kw)
e = eng.Engine({"user": {"name": "astrid"}, "apps": {"gamedev": True}}, emit=lambda d: None, target=home / "tg2", log=home / "engine.log")
e.godot()
ok("…offline while installing: the first start gets it", not e.p["apps"].get("godotHere") and eng.first_start_tasks(e.p)["godot"] == "fetch")
eng.subprocess.run, eng.os.chown = real_run, os_chown

# ================================================================================ updates, sign-in, the shell, Files
import huginn_osupdate as up  # noqa: E402
inc.kept_out_packages = lambda root="/": {"melt", "python3-mlt"}
def dpkg_runner(argv, timeout=0, env=None):
    return 0, ""                                                   # (nothing installed: everything listed is missing)
miss = up.missing_packages(KIT, dpkg_runner)
ok("Software Update doesn't bring back a left-out app's packages", "melt" not in miss and "python3-mlt" not in miss and "frei0r-plugins" in miss and "git" in miss)

import huginn_signind as sd  # noqa: E402
sroot = home / "sroot"
(sroot / "usr/share/wayland-sessions").mkdir(parents=True)
(sroot / "usr/share/wayland-sessions/huginn-game.desktop").write_text("[Desktop Entry]\n")
ok("sign-in: Game Mode offered while Valhalla is here", [x["id"] for x in sd.sessions(sroot)] == ["huginn", "game"])
inc.save(sroot, ["games"])
ok("…not when it was left out", [x["id"] for x in sd.sessions(sroot)] == ["huginn"])

share = home / "share"
(share / "local/applications").mkdir(parents=True)
(share / "sys/applications").mkdir(parents=True)
for k in ("tempo", "notes"):
    (share / f"sys/applications/huginn-{k}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={k.title()}\nExec=python3 /x/huginn_app.py {k}\n"
                                                               f"MimeType=audio/midi;text/plain;\n")
(share / "local/applications/huginn-tempo.desktop").write_text(inc.hidden_entry("tempo"))
os.environ["XDG_DATA_DIRS"] = f"{share / 'local'}:{share / 'sys'}"
import huginn_shell as hs  # noqa: E402
names = [a["name"] for a in hs.Apps._scan()]
ok("the shell's launcher: the hidden app isn't there, the others are", "Tempo" not in names and "Notes" in names, names)
fb = ha.Files(home, persist=False)
fb._kinds = lambda path: ["text/plain"]                          # (no MIME database needed for this)
(home / "notes.txt").write_text("hello")
rows = fb.appsFor(str(home / "notes.txt"))
ok("Files' Open with: not the hidden app", [r["id"] for r in rows] == ["huginn-notes.desktop"], rows)

# ================================================================================ the live session's polkit rule (its scope)
from PySide6.QtQml import QJSEngine  # noqa: E402
js = QJSEngine()
js.evaluate("var rule = null; var live = true; var polkit = {Result: {YES: 'yes', NOT_HANDLED: 'no'}, addRule: function (f) { rule = f; },"
            " spawn: function () { if (!live) throw 'not live'; }};")
js.evaluate((KIT / "config/overlay/etc/polkit-1/rules.d/49-huginn-live-installer.rules").read_text())
def asks(action, program="", user="huginn", is_live=True):
    js.globalObject().setProperty("live", is_live)
    return js.evaluate(f"rule({{id: {json.dumps(action)}, lookup: function (k) {{ return k === 'program' ? {json.dumps(program)} : ''; }}}},"
                       f" {{user: {json.dumps(user)}, local: true, active: true}})").toString()
ok("live: Sunna's own actions and putting in software need no password",
   asks("org.huginn.installer") == "yes" and asks("org.freedesktop.packagekit.package-install") == "yes"
   and asks("org.freedesktop.policykit.exec", "/usr/bin/apt-get") == "yes" and asks("org.freedesktop.policykit.exec", "/usr/libexec/huginn-system-settings") == "yes")
ok("…but pkexec of any other program asks, as do other people and an installed system",
   asks("org.freedesktop.policykit.exec", "/usr/bin/bash") == "no" and asks("org.freedesktop.policykit.exec", "/tmp/x") == "no"
   and asks("org.huginn.installer", user="astrid") == "no" and asks("org.huginn.installer", is_live=False) == "no"
   and asks("org.freedesktop.systemd1.manage-units") == "no")

# ================================================================================ the App Store's Add back (demo)
st = ha.Store(True)
st._demo_left = ["clips", "games"]
ok("App Store: left-out apps listed by name", [x["name"] for x in st.leftOut] == ["Clips", "Valhalla"])
kit = next((st._kit(k) for k in st._kits if "games" in k["own"] or "gamemode" in k["own"]), None)
ok("…a kit shows Valhalla's place as Add back", kit is None or any(o["out"] for o in kit["own"] if o["key"] in ("games", "gamemode")))
st.addBack("files"); st.addBack("clips")
ok("…Add back brings one back; anything else is ignored", [x["key"] for x in st.leftOut] == ["games"])

print(f"included: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
