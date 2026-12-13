#!/usr/bin/env python3
"""Reopen apps (Settings › Desktop & Dock) brings back the apps that were open after signing out and in again, or after
the desktop restarted, but never after the computer itself restarted: a new boot starts clean (backlog item 32).
Runs the session's own note_apps / reopen_apps with a temporary state folder, a fake boot ID and a fake launcher.
Usage: session_clean_restart_test.py <kit root>   (not as root)"""
import json, os, sys, tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else "/src")
home = tempfile.mkdtemp(prefix="clean-restart-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_STATE_HOME=home + "/state",
                  QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:400], flush=True)


import huginn_sessiond as hs  # noqa: E402

hs.LIVE = False
launched = []


class FakeInfo:
    """Stands in for Gio.DesktopAppInfo: launching an app only notes its name."""
    def __init__(self, name):
        self.name = name

    @classmethod
    def new(cls, desktop):
        return cls(desktop[:-len(".desktop")])

    def launch(self, files, context):
        launched.append(self.name)
        return True


hs.Gio.DesktopAppInfo = FakeInfo


class Timer:
    started = 0

    def start(self):
        Timer.started += 1


state = Path(home) / "state"
boot_file = Path(home) / "boot_id"


class Fake:
    """Only what reopen_apps and note_apps use, borrowed from the real Session (no D-Bus, no windows)."""
    LAST_APPS = state / "huginn" / "last-apps.json"
    NOT_REOPENED = hs.Session.NOT_REOPENED
    BOOT_ID = boot_file
    _compositor = True
    _apps_timer = Timer()
    sb = None
    note_apps = hs.Session.note_apps
    reopen_apps = hs.Session.reopen_apps
    _shell_setting = hs.Session._shell_setting

    def _open_apps(self):
        return ["huginn-files", "huginn-music"]

    def __getattr__(self, name):              # the new helpers (_boot_id, _last_apps, _launch_app), when there are any
        return getattr(hs.Session, name).__get__(self)


def boot(n):
    boot_file.write_text(f"0000000{n}-1111-2222-3333-444444444444\n")


def setting(on):
    folder = Path(home) / "config" / "huginn-shell"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(json.dumps({"reopenApps": "true" if on else "false"}))


def sign_in():
    launched.clear()
    Fake().reopen_apps()
    return list(launched)


s = Fake()
setting(True)

# 1. same boot: signing out and in again (or the desktop coming back after a crash) reopens what was open
boot(1)
s.note_apps()
saved = json.loads(Fake.LAST_APPS.read_text())
ok("the list notes which boot it was noted in", saved.get("apps") == ["huginn-files", "huginn-music"] and saved.get("boot", "").startswith("00000001"), saved)
ok("same boot, signed in again: the apps come back", sign_in() == ["huginn-files", "huginn-music"], launched)

# 2. a new boot: nothing comes back
boot(2)
ok("after the computer restarted: nothing reopens", sign_in() == [], launched)

# 3. a list from before this check (no boot in it): nothing comes back
Fake.LAST_APPS.write_text(json.dumps({"apps": ["huginn-files", "huginn-music"]}))
ok("an old-format list (no boot ID): nothing reopens", sign_in() == [], launched)

# no boot ID to compare with (no /proc): nothing reopens either
s.note_apps()
boot_file.unlink()
ok("with no boot ID to read: nothing reopens", sign_in() == [], launched)

# 4. the setting off: nothing comes back, even on the same boot
boot(3)
s.note_apps()
setting(False)
ok("setting off, same boot: nothing reopens", sign_in() == [], launched)
setting(True)
ok("…and on again, same boot: they come back", sign_in() == ["huginn-files", "huginn-music"], launched)
ok("the noting goes on after every sign-in", Timer.started == 6, Timer.started)

# what Settings says matches what happens
qml = (KIT / "apps/qml/SetDesktop.qml").read_text()
ok("Settings' switch says a restart of the computer starts clean",
   "Reopen apps after signing out or a desktop restart" in qml and "A restart of the computer always starts clean." in qml and 'pg.sw("reopenApps")' in qml)

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
