#!/usr/bin/env python3
"""Sunna OS's apps: the one program that starts every app, with the shell's theme, settings and component kit.

  huginn_app.py <app> [file or folder to open]
  apps: every key of APPS below (files calendar mail settings music notes photos writer …)
  options:  --dark | --light   --realm NAME   --demo (sample content)   --shot out.png (render and exit)

Each app is a QML file in qml/ plus a backend: a huginn_app_<name>.py split from this file, or a module of its own.
"""
import argparse
import json
import os
import shutil
import subprocess  # noqa: F401 — huginn_app.subprocess is what music_albums_test stands in for ffprobe
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
for shell_dir in (HERE.parent / "shell", Path("/usr/share/huginn-shell")):
    if (shell_dir / "huginn_shell.py").is_file():
        sys.path.insert(0, str(shell_dir))
        break

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402,F401

from huginn_shell import make_theme  # noqa: E402
# (moved to a file of its own; every name is still huginn_app.X too, for the tests and whoever asks here)
from huginn_app_core import (AUDIO, DATA_HOME, DOCS, DOUBLE_ENDINGS, IMAGES, VIDEO, _rm, _uid, copy_stat, file_kind,  # noqa: E402,F401 — some only pass through
                             free_name, fsync_dir, fsync_file, human_size, mount_of, move_to_trash, natural, said_place, same_drive,
                             send_by_mail, split_name, trash_bins, trash_home, trash_items, without_place)


# The backends load when their app asks for them, not with this file: main() imports the one it starts, and these names
# are fetched the first time anyone asks for huginn_app.X (the tests do).
_MOVED = {name: module for module, names in {
    "huginn_app_calendar": "Calendar",
    "huginn_app_thumbs": "EditView FileThumb OFFICE_THUMBS RoundThumb",
    "huginn_app_documents": "CodeStyler Documents LANGUAGES TEXT_LIMIT TEXT_SUFFIXES",
    "huginn_app_files": "Files FIND_LIMIT KIND_NAMES LIVE_MOUNTS MAX_TABS NET_SCHEMES READ_INSIDE THUMBED TRASH",
    "huginn_app_notes": "NOTE_MARK Notes NoteStyler",
    "huginn_app_photos": "Photos",
    "huginn_app_terminal": "CTRL_PUNCT hup_session plain_title Shell ShellRows Terminal",
    "huginn_app_screenshot": "Capture",
    "huginn_app_archives": "ARCHIVE_SUFFIXES Archives bsdtar_list UNPACK_MOST_FILES",
    "huginn_app_media": "clock_words Library media_tags read_subtitles",
    "huginn_app_calculator": "Calculator",
    "huginn_app_clock": "Clock",
    "huginn_app_store": "CATEGORIES CATEGORY_MAP SAMPLE_APPS SAMPLE_DEBS SAMPLE_QT SAMPLE_SHELVES Store",
}.items() for name in names.split()}


def __getattr__(name: str):
    """huginn_app.X for what moved to a file of its own (PEP 562). main() can't use it: a plain name inside this file isn't looked up here."""
    if name not in _MOVED:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib
    value = getattr(importlib.import_module(_MOVED[name]), name)
    globals()[name] = value
    return value


# ------------------------------------------------------------------------------------------- Settings
class System(QObject):
    """Read-only facts for Settings > About."""

    @Property("QVariantList", constant=True)
    def about(self):
        info = {}
        try:
            for line in Path("/etc/os-release").read_text().splitlines():
                key, _, value = line.partition("=")
                info[key] = value.strip('"')
        except OSError:
            pass
        mem = ""
        try:
            mem = human_size(int(Path("/proc/meminfo").read_text().split()[1]) * 1024)
        except (OSError, ValueError, IndexError):
            pass
        uname = os.uname() if hasattr(os, "uname") else None
        disk = shutil.disk_usage(Path.home())
        rows = [("System", info.get("PRETTY_NAME", sys.platform)), ("Kernel", uname.release if uname else ""),
                ("Computer name", uname.nodename if uname else ""), ("Processor cores", str(os.cpu_count() or "")),
                ("Memory", mem), ("Storage", f"{human_size(disk.free)} free of {human_size(disk.total)}")]
        return [{"name": k, "value": v} for k, v in rows if v]


# Huginn's apps with names of their own, and what each is: said beside the name wherever someone new might meet it.
NAMED_APPS = [("code", "Code editor"), ("easel", "Pictures & drawing"), ("clips", "Video editor"), ("tempo", "Music studio"), ("animate", "Animation"),
              ("games", "Your games"), ("phone", "Phone link"), ("backup", "Backup"), ("monitor", "System monitor"), ("machines", "Virtual machines")]

APPS = {"files": ("Files", "Files.qml"), "calendar": ("Calendar", "Calendar.qml"), "mail": ("Mail", "Mail.qml"),
        "settings": ("Settings", "SettingsApp.qml"), "monitor": ("Lookout", "Monitor.qml"),
        "store": ("App Store", "Store.qml"), "video": ("Media Player", "Video.qml"), "music": ("Music", "Music.qml"),
        "notes": ("Notes", "Notes.qml"), "photos": ("Photos", "Photos.qml"), "documents": ("PDF Reader", "Documents.qml"),
        "calculator": ("Calculator", "Calculator.qml"), "clock": ("Clock", "Clock.qml"), "terminal": ("Terminal", "Terminal.qml"),
        "screenshot": ("Screenshot", "Screenshot.qml"), "lens": ("Look Up", "Lens.qml"), "archives": ("Archives", "Archives.qml"), "welcome": ("Welcome", "Welcome.qml"),
        "writer": ("Writer", "Writer.qml"), "sheets": ("Sheets", "Sheets.qml"), "slides": ("Slides", "Slides.qml"),
        "passwords": ("Passwords", "Passwords.qml"), "contacts": ("Contacts", "Contacts.qml"), "weather": ("Weather", "Weather.qml"),
        "backup": ("Muninn", "Backup.qml"), "disks": ("Disks", "Disks.qml"), "camera": ("Camera", "Camera.qml"),
        "recorder": ("Voice Recorder", "Recorder.qml"),
        "reminders": ("Reminders", "Reminders.qml"), "phone": ("Bifrost", "Phone.qml"), "print": ("Print & Scan", "PrintScan.qml"), "maps": ("Maps", "Maps.qml"), "podcasts": ("Podcasts", "Podcasts.qml"), "books": ("Books", "Books.qml"), "translate": ("Translate", "Translate.qml"), "games": ("Valhalla", "Games.qml"),
        "authenticator": ("Authenticator", "Authenticator.qml"), "feeds": ("Feeds", "Feeds.qml"), "money": ("Money", "Money.qml"), "shortcuts": ("Shortcuts", "Shortcuts.qml"), "clips": ("Clips", "Clips.qml"), "privacy": ("Privacy Report", "Privacy.qml"), "messages": ("Messages", "Messages.qml"), "characters": ("Characters", "Characters.qml"), "godot": ("Godot Manager", "Godot.qml"), "gamemode": ("Game Mode", "GameMode.qml"), "animate": ("Flipbook", "Animate.qml"), "fonts": ("Fonts", "Fonts.qml"), "sharing": ("Screen Sharing", "Sharing.qml"), "help": ("Help", "Help.qml"), "code": ("Forge", "Code.qml"),
        "easel": ("Easel", "Easel.qml"), "scan": ("Scan", "Scan.qml"), "machines": ("Hangar", "Machines.qml"), "tempo": ("Tempo", "Tempo.qml"), "devices": ("Devices", "Devices.qml"),
        "installer": ("Install Sunna OS", "Installer.qml")}


def apply_ui_scale() -> None:
    """Accessibility's "Make everything bigger": Qt scales the whole window (text, controls, pictures) when it starts."""
    if os.environ.get("QT_SCALE_FACTOR"):
        return
    try:
        saved = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "settings.json").read_text(encoding="utf-8"))
        scale = float(saved.get("uiScale", "1"))
    except (OSError, ValueError, TypeError, AttributeError):
        return
    if 1.0 < scale <= 2.0:
        os.environ["QT_SCALE_FACTOR"] = f"{scale:g}"


def name_process(name: str) -> None:
    """The name top, Monitor and earlyoom see for this process (its comm), in place of "python3": earlyoom
    (/etc/default/earlyoom) is told to leave the shell, the session daemon and their helpers be."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(15, name.encode()[:15], 0, 0, 0)          # PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("app", choices=sorted(APPS))
    ap.add_argument("target", nargs="?", default="", help="a folder (files) or a media file (video, music) to open")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--shot", metavar="PNG")
    ap.add_argument("--page", default="", help="settings, clock, welcome: page to open")
    ap.add_argument("--background", action="store_true", help="mail: start with no window, to watch the inbox")
    ap.add_argument("--first-run", action="store_true", help="welcome: show only if it has never been shown")
    ap.add_argument("--realm", default="")
    ap.add_argument("--run", nargs=argparse.REMAINDER, default=None, help="terminal: run this command instead of the shell (x-terminal-emulator -e)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dark", action="store_true")
    mode.add_argument("--light", action="store_true")
    args = ap.parse_args()

    name_process(f"huginn-{args.app}")
    title, qml = APPS[args.app]
    if args.app == "welcome" and not (args.demo or args.shot or args.first_run):
        # The tour runs on the desktop itself, in the shell: ask it to (a session without Huginn's shell gets the window)
        try:
            from gi.repository import Gio
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync("org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", "Tour", None, None,
                                                                Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
            return 0
        except Exception:  # noqa: BLE001 — no shell: the window below
            pass
    welcomed = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "welcomed"
    if args.app == "welcome" and args.first_run and welcomed.exists():
        return 0                                         # the tour shows itself once (marked once it has shown: below)
    apply_ui_scale()
    app = QGuiApplication(sys.argv[:1])
    if args.app == "installer" and not args.demo and not os.environ.get("QT_SCALE_FACTOR") and app.primaryScreen():
        # The installer is laid out for 1000 × 680 at least. A smaller screen (a virtual machine before its drivers:
        # 800 × 600) gets it drawn smaller, whole, rather than cut off: started again, scaled to fit.
        geo = app.primaryScreen().geometry()
        fit = min(1.0, geo.width() / 1000, geo.height() / 680)
        if 0.4 < fit < 0.98:
            os.environ["QT_SCALE_FACTOR"] = f"{fit:.3f}"
            os.execv(sys.executable, [sys.executable] + sys.argv)
    app.setApplicationName(title)
    app.setDesktopFileName(f"huginn-{args.app}")
    if args.app == "installer":                              # the installer is always glass over the night sky: light
        args.dark, args.light = True, False                  # text on it, whatever --light says (dark text was unreadable)
    tokens, settings, theme = make_theme(args.dark, args.light, args.realm, persist=not args.shot, app=args.app)   # each app: its own colour

    sp = QStandardPaths
    target = Path(args.target).expanduser() if args.target else None
    if target and target.is_file() and not (args.shot or args.demo):     # the shared recent list (start menu, Search)
        import huginn_recent
        huginn_recent.note(str(target), f"huginn-{args.app}", f"python3 /usr/share/huginn-apps/huginn_app.py {args.app} %u")
    if args.app == "files":
        from huginn_app_files import Files
        backend = Files(target if target and target.exists() else Path.home(), persist=not (args.shot or args.demo))
    elif args.app == "calendar":
        from huginn_app_calendar import Calendar
        backend = Calendar(args.demo, target, args.page)
    elif args.app == "mail":
        import huginn_mail
        backend = huginn_mail.Mail(args.demo, None, args.target or "")
        if args.background and not (backend.hasAccount and backend.stayOn):
            backend.stop()
            return 0
        if not (args.demo or args.shot) and not backend.listen(show=not args.background):
            backend.stop()                                         # Mail is already open: it has the link now
            return 0
        app.setQuitOnLastWindowClosed(False)                       # closing the window can leave Mail watching the inbox
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "monitor":
        from huginn_monitor import Monitor
        backend = Monitor(args.demo)
    elif args.app == "store":
        from huginn_app_store import Store
        backend = Store(args.demo, apps=APPS)
        if args.demo and args.page:                         # previews: an app's page (its id)
            backend.show(args.page)
    elif args.app == "music":
        from huginn_app_media import Library
        backend = Library(AUDIO, Path(sp.writableLocation(sp.MusicLocation) or Path.home() / "Music"), args.demo, str(target or ""))
    elif args.app == "video":
        from huginn_app_media import Library
        backend = Library(VIDEO, Path(sp.writableLocation(sp.MoviesLocation) or Path.home() / "Videos"), args.demo, str(target or ""))
    elif args.app == "notes":
        from huginn_app_notes import Notes
        backend = Notes(target, args.demo)
    elif args.app == "photos":
        from huginn_app_photos import Photos
        backend = Photos(target, args.demo)
    elif args.app == "documents":
        from huginn_app_documents import Documents
        backend = Documents(target, args.demo)
    elif args.app == "calculator":
        from huginn_app_calculator import Calculator
        backend = Calculator(args.demo)
    elif args.app == "clock":
        from huginn_app_clock import Clock
        backend = Clock(args.demo)
    elif args.app == "terminal":
        from huginn_app_terminal import Terminal
        backend = Terminal(settings, target, args.run)
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "lens":
        import huginn_lens
        backend = huginn_lens.Lens(args.demo)
    elif args.app == "screenshot":
        from huginn_app_screenshot import Capture
        backend = Capture(str(target) if target and target.is_file() else "")
        backend._framing = args.page == "frame" and bool(backend._image)      # for previews: start with the frame up
    elif args.app == "archives":
        from huginn_app_archives import Archives
        backend = Archives(target)
    elif args.app in ("passwords", "contacts", "weather", "backup", "disks", "camera", "recorder"):
        import huginn_more
        # (a picture of the window is never of the real vault: --shot alone rendered live passwords and codes)
        backend = {"passwords": lambda: huginn_more.Vault(None, args.demo or bool(args.shot)),
                   "contacts": lambda: huginn_more.Contacts(args.demo), "weather": lambda: huginn_more.Weather(args.demo),
                   "backup": lambda: huginn_more.Backup(args.demo), "disks": lambda: huginn_more.Disks(args.demo),
                   "camera": lambda: huginn_more.Shelf("camera", args.demo), "recorder": lambda: huginn_more.Shelf("recorder", args.demo)}[args.app]()
        if args.app == "contacts" and target and target.is_file():
            QTimer.singleShot(0, lambda: backend.importFile(str(target)))      # opened on a .vcf: bring its people in
    elif args.app == "reminders":
        import huginn_reminders
        backend = huginn_reminders.Reminders(args.demo)
    elif args.app in ("phone", "print", "maps", "podcasts", "books", "translate"):
        import huginn_extra
        backend = huginn_extra.make(args.app, args.demo, args.target if args.app in ("phone", "maps") else target)
    elif args.app == "games":
        import huginn_games
        backend = huginn_games.Games(args.demo, target)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "feeds":
        import huginn_feeds
        backend = huginn_feeds.Feeds(args.demo, args.target)
    elif args.app == "money":
        import huginn_money
        backend = huginn_money.Money(args.demo, target)
    elif args.app == "shortcuts":
        import huginn_shortcuts
        backend = huginn_shortcuts.Shortcuts(args.demo)
    elif args.app == "clips":
        import huginn_clips
        clips_frames = huginn_clips.FrameProvider()
        backend = huginn_clips.Clips(args.demo, target, provider=clips_frames)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "privacy":
        import huginn_privacy
        backend = huginn_privacy.Privacy(args.demo)
    elif args.app == "messages":
        import huginn_messages
        if args.background and not args.demo and not ((huginn_messages.HOME / "signed-in").exists() and huginn_messages.Messages.stay_wanted()):
            return 0                                               # nothing to keep an eye on
        backend = huginn_messages.Messages(args.demo)
        if not (args.demo or args.shot) and not backend.listen(show=not args.background):
            return 0                                               # Messages was already running: it came forward
        app.setQuitOnLastWindowClosed(args.demo or bool(args.shot) or not backend.stayOn)
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "characters":
        import huginn_chars
        backend = huginn_chars.Characters(args.demo)
    elif args.app == "godot":
        from forge_qml import godot_qt as huginn_godot
        backend = huginn_godot.GodotManager(args.demo)
    elif args.app == "gamemode":
        import huginn_gamemode
        backend = huginn_gamemode.GameMode(args.demo)
    elif args.app == "animate":
        import huginn_animate
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_animate.AnimStage, "Huginn.Animate", 1, 0, "AnimStage")
        backend = huginn_animate.Animate(args.demo, str(target or ""))
    elif args.app == "fonts":
        import huginn_fonts
        backend = huginn_fonts.Fonts(args.demo, str(target or ""))
    elif args.app == "sharing":
        import huginn_sharing
        backend = huginn_sharing.Sharing(args.demo)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "help":
        import huginn_help
        backend = huginn_help.Help(args.demo, args.target or "")
    elif args.app == "code":
        import huginn_code
        bug = args.page[4:] if args.page.startswith("bug:") else ""
        if bug and not target:                                     # (a bug report alone: its game's project, if Forge has had it open)
            from forge_core import game as huginn_code_game
            target = huginn_code_game.project_for_report(bug) or target
        from huginn_app_terminal import Shell
        backend = huginn_code.Code(args.demo, str(target or ""), shell_class=Shell, settings=settings, trash=move_to_trash)
        if not (args.demo or args.shot) and not backend.listen(str(target or ""), bug):
            return 0                                               # Code was already open: the file went to it
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "easel":
        import huginn_easel_ui
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_easel_ui.EaselView, "Huginn.Easel", 1, 0, "EaselView")
        backend = huginn_easel_ui.Easel(args.demo, str(target or ""))
    elif args.app == "installer":
        import huginn_installer
        backend = huginn_installer.Installer(args.demo)
        if args.demo and args.page:                         # previews: "disk" or "disk:shrink" opens that step
            step, _, mode = args.page.partition(":")
            if mode:
                backend.setMode(mode)
            backend.showStep(step)
    elif args.app == "tempo":
        import huginn_tempo
        import huginn_tempo_editor
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_tempo_editor.WaveView, "Huginn.Tempo", 1, 0, "WaveView")
        backend = huginn_tempo.Tempo(args.demo)
        app.aboutToQuit.connect(backend.leaving)
        if args.demo and args.page == "editor":                    # previews: the sound editor with a recording in it
            backend.editor.openDemo()
        if target is not None and not args.demo:                   # a song folder, a MIDI file, a film, or a sound to edit
            if target.is_dir() and target.suffix == ".tempo":
                backend.openProject(str(target))
            elif target.is_file() and target.suffix.lower() in huginn_tempo_editor.ed.READS:
                backend.editor.openFile(str(target))               # Open With › Tempo: the sound editor
            elif target.is_file():
                backend.importFiles([str(target)])
    elif args.app == "devices":
        import huginn_devices
        backend = huginn_devices.Devices(args.demo)
        app.aboutToQuit.connect(backend.leaving)
        if args.demo and args.page:                        # previews: a device's family, "lighting" or "headset"
            backend.select(args.page)
    elif args.app == "machines":
        import huginn_machines
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_machines.Screen, "Huginn.Machines", 1, 0, "MachineScreen")
        backend = huginn_machines.Machines(args.demo)
        app.aboutToQuit.connect(backend.leaving)          # running machines are saved, to carry on next time
    elif args.app == "scan":
        import huginn_scan
        backend = huginn_scan.Scan(args.demo)
    elif args.app == "settings":
        import huginn_settings
        backend = huginn_settings.SystemSettings(args.demo, settings)
    elif args.app == "authenticator":
        import huginn_auth
        backend = huginn_auth.Authenticator(None, args.demo or bool(args.shot))
    elif args.app in ("writer", "sheets", "slides"):
        if args.app == "writer":
            import huginn_writer
            backend = huginn_writer.Writer(target, args.demo)
        elif args.app == "sheets":
            import huginn_sheets
            backend = huginn_sheets.Sheets(target, args.demo)
        else:
            import huginn_slides
            backend = huginn_slides.Slides(target, args.demo)
    else:
        backend = System()                               # settings and welcome

    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    from huginn_picker import Picker
    picker = Picker(engine, args.app)                    # Open…: the desktop's own Open window, through the portal
    ctx.setContextProperty("Picker", picker)
    ctx.setContextProperty("Theme", theme)
    ctx.setContextProperty("Settings", settings)
    ctx.setContextProperty("Backend", backend)
    # The dock's live island: what this app is doing (a timer, an install, a recording), and for players the standard
    # media controls (MPRIS). Previews and screenshots tell nobody.
    from huginn_live import LiveReport, Mpris
    quiet = bool(args.demo or args.shot)
    live_report = LiveReport(APPS[args.app][0], quiet=quiet)
    ctx.setContextProperty("LiveIsland", live_report)
    if hasattr(backend, "set_live"):
        backend.set_live(live_report)
    ctx.setContextProperty("Mpris", Mpris(args.app, APPS[args.app][0], f"huginn-{args.app}", quiet=quiet) if args.app in ("music", "podcasts", "video") else None)
    if args.app in ("music", "video"):                       # Eclipsa Audio (IAMF): rendered and played past Qt (huginn_iamf)
        import huginn_iamf
        eclipsa = huginn_iamf.Eclipsa("Music" if args.app == "music" else "Video", app)
        app.aboutToQuit.connect(eclipsa.stop)
        ctx.setContextProperty("Eclipsa", eclipsa)
    ctx.setContextProperty("demo", args.demo)
    ctx.setContextProperty("startPage", args.page)
    ctx.setContextProperty("startHidden", bool(args.background))
    # Sunna OS's logo: the large version, in its colours for dark backgrounds (branding/sunna-os). A page wanting another
    # swaps the name's parts: "-large-" for "-medium-" or "-small-", "-on-dark" for "-on-light". The app icon before it.
    brand = "huginn-os/branding/sunna-logo-large-on-dark.svg"
    logo = next((str(f) for f in (Path("/usr/share") / brand, HERE.parent / "config/overlay/usr/share" / brand,
                                  Path("/usr/share/icons/hicolor/256x256/apps/huginn-os.png"),
                                  HERE.parent / "config/overlay/usr/share/icons/hicolor/256x256/apps/huginn-os.png") if f.is_file()), "")
    ctx.setContextProperty("osLogo", QUrl.fromLocalFile(logo).toString() if logo else "")
    if args.app == "welcome":                                     # the apps with names of their own, met once on the tour
        def pic(key):
            f = next((f for f in (Path(f"/usr/share/icons/hicolor/128x128/apps/huginn-{key}.png"), HERE.parent / f"config/overlay/usr/share/icons/hicolor/128x128/apps/huginn-{key}.png") if f.is_file()), None)
            return QUrl.fromLocalFile(str(f)).toString() if f else ""
        ctx.setContextProperty("namedApps", [{"name": APPS[k][0], "job": job, "icon": pic(k)} for k, job in NAMED_APPS])
    if args.app == "photos":
        from huginn_app_thumbs import EditView, RoundThumb
        engine.addImageProvider("roundthumb", RoundThumb())
        engine.addImageProvider("photoedit", EditView(backend))
    if args.app == "files":
        from huginn_app_thumbs import FileThumb
        engine.addImageProvider("filethumb", FileThumb())
    if args.app == "clips":
        engine.addImageProvider("clips", clips_frames)
    if args.app == "easel":
        engine.addImageProvider("easel", huginn_easel_ui.EaselThumbs(backend))
    if args.app == "code":
        engine.addImageProvider("minimap", huginn_code.MinimapProvider(backend))
        import huginn_shader_preview
        engine.addImageProvider("shadertex", huginn_shader_preview.ShaderTextures())       # what a shader preview samples
    if args.app == "scan":
        engine.addImageProvider("scan", huginn_scan.ScanImages(backend))
    if args.app == "monitor":                                     # apps' icons in System Monitor
        from huginn_shell import SysIcon
        engine.addImageProvider("sysicon", SysIcon())
    if args.app in ("settings", "store"):
        from huginn_shell import SysIcon
        engine.addImageProvider("sysicon", SysIcon())
        import huginn_updates
        updates = huginn_updates.Updates(args.demo, settings)
        ctx.setContextProperty("Updates", updates)
        if args.app == "settings":
            import huginn_sync
            sync = huginn_sync.SyncSettings(args.demo)
            ctx.setContextProperty("Sync", sync)
            import huginn_dictate
            dictation = huginn_dictate.DictationSettings(args.demo)
            ctx.setContextProperty("Dictation", dictation)
            dictation.said.connect(lambda msg, bad: backend.said.emit(msg, bad) if hasattr(backend, "said") else None)
            import huginn_deskprefs
            deskprefs = huginn_deskprefs.DeskPrefs()
            ctx.setContextProperty("DeskPrefs", deskprefs)
            import huginn_accounts
            accounts = huginn_accounts.Accounts(args.demo)
            ctx.setContextProperty("Accounts", accounts)
        updates.said.connect(lambda msg, bad: backend.said.emit(msg, bad) if hasattr(backend, "said") else None)
    ai = None
    if args.app in ("settings", "writer", "mail", "code", "notes", "documents", "feeds", "translate"):   # Huginn AI (Settings › AI); off until it's turned on
        import huginn_ai
        ai = huginn_ai.make(bool(args.demo), args.app)
    ctx.setContextProperty("AI", ai)
    menu = None
    if not (args.shot or args.demo):                     # the top bar's one menu asks the app for its menus
        from huginn_menu import AppMenu
        menu = AppMenu(args.app, title, engine, backend)
    ctx.setContextProperty("AppMenu", menu)              # also: the fill button's layouts (AppMenu.snap)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / qml)))
    if engine.rootObjects() and args.app == "welcome" and args.first_run:
        # marked now the tour is on screen (it was marked before: a tour that failed to open never came back)
        def mark_welcomed():
            try:
                welcomed.parent.mkdir(parents=True, exist_ok=True)
                welcomed.touch()
            except OSError:
                pass
        QTimer.singleShot(2000, mark_welcomed)
    if not engine.rootObjects():
        return 1
    if args.shot:
        window = engine.rootObjects()[0]

        def grab():
            if not window.grabWindow().save(args.shot):          # (a picture that wasn't saved was an exit 0)
                print(f"huginn: the picture couldn't be saved to {args.shot}", file=sys.stderr)
                app.exit(3)
                return
            app.quit()
        try:
            delay = max(0, min(60000, int(os.environ.get("HUGINN_SHOT_DELAY", "900"))))
        except ValueError:
            delay = 900
        QTimer.singleShot(4800 if args.app == "monitor" else delay, grab)
    else:
        # the app's own crashes are kept, as games' are: an error in a slot left only a traceback nobody saw from the
        # dock (it carries on after one: this writes it down, in ~/.local/state/huginn/crashes)
        def keep_crash(kind, value, tb):
            import traceback
            try:
                where = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "huginn" / "crashes"
                where.mkdir(mode=0o700, parents=True, exist_ok=True)
                f = where / f"{args.app}-{time.strftime('%Y%m%d-%H%M%S')}.txt"
                with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as out:
                    out.write("".join(traceback.format_exception(kind, value, tb)))
                for old in sorted(where.glob("*.txt"))[:-50]:
                    old.unlink(missing_ok=True)
            except OSError:
                pass
            sys.__excepthook__(kind, value, tb)
        sys.excepthook = keep_crash
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
