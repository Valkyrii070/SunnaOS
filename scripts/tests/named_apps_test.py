#!/usr/bin/env python3
"""The apps with names of their own (Forge, Flipbook, Valhalla, Bifrost, Muninn, Lookout, Hangar): each says what it is
wherever someone new might meet it, and is found by its job. Launcher entries, the Welcome tour's list, Settings'
search, other apps' first mentions, and Muninn's notices (a failed backup, a week without one).
Usage: named_apps_test.py <kit root>   (not as root)"""
import os, re, sys, tempfile, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else "/src")
home = tempfile.mkdtemp(prefix="named-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:400], flush=True)


NAMED = {"code": ("Forge", "code"), "animate": ("Flipbook", "animate"), "games": ("Valhalla", "games"), "phone": ("Bifrost", "phone"),
         "backup": ("Muninn", "backup"), "monitor": ("Lookout", "system monitor"), "machines": ("Hangar", "machines")}
apps_dir = KIT / "config/overlay/usr/share/applications"
for key, (name, old) in NAMED.items():
    entry = dict(l.split("=", 1) for l in (apps_dir / f"huginn-{key}.desktop").read_text().splitlines() if "=" in l and not l.startswith("#"))
    ok(f"{name}: named, says what it is, and is found by its old name", entry.get("Name") == name and entry.get("X-Huginn-Job") and entry.get("GenericName") == entry.get("X-Huginn-Job")
       and old in entry.get("Keywords", "").split(";"), entry)

src = (KIT / "apps/huginn_app.py").read_text()
import huginn_app as ha
ok("the window names are the new ones", all(ha.APPS[k][0] == n for k, (n, _) in NAMED.items()), {k: ha.APPS[k][0] for k in NAMED})
ok("the Welcome tour meets all ten named apps, each with its job", len(ha.NAMED_APPS) == 10 and all(j for _, j in ha.NAMED_APPS)
   and {ha.APPS[k][0] for k, _ in ha.NAMED_APPS} >= {"Forge", "Easel", "Clips", "Tempo", "Flipbook", "Valhalla", "Bifrost", "Muninn", "Lookout", "Hangar"})
welcome = (KIT / "apps/qml/Welcome.qml").read_text()
ok("…on a step of its own, before \"You're ready\"", welcome.index("Some apps have names") < welcome.index("You're ready") and "win.step === 4" in welcome)

settings = (KIT / "apps/qml/SettingsApp.qml").read_text()
for plain, name in (("Backup", "Muninn"), ("Your phone", "Bifrost"), ("Games", "Valhalla"), ("System monitor", "Lookout"), ("Virtual machines", "Hangar")):
    ok(f"Settings' search: “{plain.lower()}” finds {name}, under the plain word", re.search(r'\["[a-z]+", "%s", "%s", "[^"]*%s' % (plain, name, plain.lower().split()[-1]), settings) is not None)
ok("…and opens the app", 'indexOf("app:") === 0) { Backend.openApp(' in settings)
ok("Storage and Bluetooth say which app backs up and links phones", "Muninn (Backup)" in (KIT / "apps/qml/SetStorage.qml").read_text()
   and "Bifrost (Phone)" in (KIT / "apps/qml/SetBluetooth.qml").read_text())

mentions = {"apps/qml/Messages.qml": "Bifrost (Phone)", "apps/huginn_shortcuts.py": "Muninn (Backup)", "apps/help/authenticator.md": "Muninn (Backup)",
            "apps/qml/SetControllers.qml": "Valhalla (Games)", "apps/huginn_sessiond.py": "Valhalla (Games)", "apps/help/godot.md": "Forge, the code editor"}
ok("other apps' first mentions say what the app is", all(m in (KIT / f).read_text() for f, m in mentions.items()),
   [f for f, m in mentions.items() if m not in (KIT / f).read_text()])
dock, switcher = (KIT / "shell/qml/Dock.qml").read_text(), (KIT / "shell/qml/Switcher.qml").read_text()
ok("the dock's tip and the window switcher add the job", dock.count('app.job ? " · " + ') == 2 and "modelData.app.job" in switcher)

import huginn_more as hm
said, now = [], time.time()
hm.backup_config = lambda: {"dest": home + "/drive-not-here", "keep": 30}
hm.backup_state({"ok_at": now - 9 * 86400})
note = lambda a, b: said.append((a, b))                                          # noqa: E731
hm.backup_run_once(notice=note, now=now)
ok("a week without a backup: said, leading with what happened, Muninn named with its job",
   said == [("No backup for 9 days", "The backup drive isn't plugged in. Plug it in, or pick another in Muninn (Backup).")], said)
said.clear()
hm.backup_run_once(notice=note, now=now + 3600)
ok("…once a day at most", said == [])
said.clear()
hm.backup_run_once(notice=note, now=now + 90000)
ok("…and the next day again", len(said) == 1 and said[0][0] == "No backup for 10 days")
os.makedirs(home + "/drive", exist_ok=True)
hm.backup_config = lambda: {"dest": home + "/drive", "keep": 30}
hm.run_backup = lambda src, dest, keep: {"ok": False, "error": "You aren't allowed to save on that drive."}
said.clear()
ok("a backup that fails: said at once", hm.backup_run_once(notice=note, now=now) == 1 and said == [("Backup failed", "You aren't allowed to save on that drive. Open Muninn (Backup) for more.")], said)
hm.run_backup = lambda src, dest, keep: {"ok": True, "error": ""}
said.clear()
ok("one that works: nothing said", hm.backup_run_once(notice=note, now=now) == 0 and said == [])
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
