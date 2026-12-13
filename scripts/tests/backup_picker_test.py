#!/usr/bin/env python3
"""Backup: the folder backups go to is chosen in the desktop's window (Picker), and a backup setting already there keeps
meaning what it did.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/backup_picker_test.py .       (not as root)"""
import json
import socket

import picker_window as pw
from picker_window import HOME, check

SETTINGS = HOME / "data/huginn/backup.json"
DRIVE, OTHER, LOCKED = HOME / "Drive", HOME / "odd #1 ", HOME / "locked"      # (a folder's name can end in a space)
MADE = DRIVE / "Huginn Backups" / socket.gethostname() / "2026-12-01 10.00.00"


def make_files():
    for folder in (MADE, OTHER, LOCKED):
        folder.mkdir(parents=True)
    (MADE / "kept.txt").write_text("kept\n")
    LOCKED.chmod(0o555)
    SETTINGS.parent.mkdir(parents=True)
    SETTINGS.write_text(json.dumps({"dest": str(DRIVE), "schedule": "weekly", "keep": 7}))


def choosing(w):
    import huginn_more
    check("the settings here are the ones the app reads", huginn_more.DATA_HOME / "backup.json" == SETTINGS, huginn_more.DATA_HOME)
    before = SETTINGS.read_bytes()
    w.js("chooseDrive()")
    asked, said = w.asks(lambda: w.click("chooseFolder"))
    check("Choose a Folder asks the desktop's window for a folder", len(asked) == 1 and asked[0][2]["directory"].unpack(), asked)
    check("a closed window changes nothing", SETTINGS.read_bytes() == before and w.backend.property("dest") == str(DRIVE) and said == ""
          and w.js('sheet.why === ""'), said)

    for path, why in ((HOME / "gone", "no folder there"), (LOCKED, "aren't allowed"), (HOME, "backing up"), (DRIVE / "Huginn Backups", "part of the backups"),
                      (MADE, "part of the backups")):
        w.picker.will_choose(path)
        w.asks(lambda: w.click("chooseFolder"))
        check(f"{path.name if path != HOME else 'the folder being backed up'}: refused, saying why, and nothing changes", why in w.js("sheet.why")
              and SETTINGS.read_bytes() == before and w.backend.property("dest") == str(DRIVE), w.js("sheet && sheet.why"))

    w.picker.will_choose(DRIVE)
    w.asks(lambda: w.click("chooseFolder"))
    check("the same place again keeps the whole setting", json.loads(SETTINGS.read_text()) == json.loads(before) and w.js("sheet === null"), SETTINGS.read_text())

    w.js("chooseDrive()")
    w.picker.will_choose(OTHER)
    _asked, said = w.asks(lambda: w.click("chooseFolder"))
    check("another folder is where backups go now, exactly as it's named", json.loads(SETTINGS.read_text()) == {"dest": str(OTHER), "schedule": "weekly", "keep": 7},
          SETTINGS.read_text())
    check("…with the warning that it's beside your files", "same drive as your files" in said, said)
    check("…and nothing is moved, made or deleted by choosing", (MADE / "kept.txt").read_text() == "kept\n" and not list(OTHER.iterdir()))


def demo(w):
    before = SETTINGS.read_bytes()
    w.js("chooseDrive()")
    w.picker.will_choose(DRIVE)
    w.asks(lambda: w.click("chooseFolder"))
    check("the demo leaves your setting alone", SETTINGS.read_bytes() == before)


def outside():
    check("no path is typed any more", "TextBox" not in (pw.ROOT / "apps/qml/Backup.qml").read_text())
    import huginn_more
    inside = str(DRIVE / "Huginn Backups")
    SETTINGS.write_text(json.dumps({"dest": inside}))
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    backup = huginn_more.Backup()
    check("a setting made before that points inside the backups still works as it did", app is not None and backup.choose(inside) == "" and backup.property("dest") == inside)


pw.run("backup", make_files, [choosing], [demo], outside)
