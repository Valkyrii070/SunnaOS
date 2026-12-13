"""Run the real Tempo window offscreen and exercise closing with unsaved audio edits."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QObject, QTimer, Qt, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest


def exercise(engine, home):
    import huginn_tempo_edit as audio
    from huginn_menu import AppMenu

    app = QGuiApplication.instance()
    app.setQuitOnLastWindowClosed(False)  # Exercise several closes in the same app.
    window = engine.rootObjects()[0]
    backend = engine.rootContext().contextProperty("Backend")
    menu = engine.rootContext().contextProperty("AppMenu")
    assert isinstance(menu, AppMenu)
    editor = backend.editor

    def until(condition):
        deadline = time.monotonic() + 10
        while not condition():
            assert time.monotonic() < deadline, (editor.busy, window.property("edSheet"))
            QTest.qWait(25)

    def click(name):
        button = window.findChild(QObject, name)
        assert button and button.property("enabled") and button.property("visible"), (
            name, button, button and button.property("enabled"), button and button.property("visible"))
        button.clicked.emit()

    def prompt(close):
        close()
        until(lambda: window.property("edSheet") == "close")
        assert window.isVisible() and editor.dirty
        return Path(window.property("editorBackupPath"))

    def reopened_file(path):
        window.show()
        editor.openFile(str(path))
        until(lambda: editor.open and not editor.busy)

    def edit():
        editor.select(0, 600)
        editor.silence()
        editor.addLabel("Edited start")
        assert editor.dirty

    def verify_backup(path, expected):
        doc = audio.Doc.open(str(path))
        try:
            assert doc.channels == expected.shape[1]
            np.testing.assert_array_equal(doc.clip.read(0, doc.length), expected)
        finally:
            doc.close()
        return json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))

    source = home / "voice.wav"
    original = audio.Doc.from_array(np.full(4800, 0.25, np.float32))
    audio.write_clip(str(source), original.clip)
    original.close()
    before = source.read_bytes()

    reopened_file(source)
    menu.trigger("win:close")
    until(lambda: not window.isVisible())
    assert window.property("edSheet") == ""
    editor.close()

    reopened_file(source)
    edit()
    abandoned = prompt(window.close)
    click("editorSheetCancel")
    assert window.property("edSheet") == "" and editor.dirty and not abandoned.exists()

    prompt(lambda: menu.trigger("app:quit"))
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert window.property("edSheet") == "" and editor.dirty
    backup = prompt(lambda: QTest.keyClick(window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier))
    expected = editor.doc().clip.read(0, editor.doc().length)
    click("editorDontSave")
    until(lambda: not window.isVisible())
    assert before == source.read_bytes()
    metadata = verify_backup(backup, expected)
    assert metadata["source"] == str(source) and metadata["labels"][0]["text"] == "Edited start"

    reopened_file(source)
    edit()
    blocked_backup = prompt(window.close)
    with patch.object(audio, "write_clip", side_effect=OSError("backup test failure")):
        click("editorDontSave")
        until(lambda: not window.property("editorCloseWorking"))
    assert window.isVisible() and editor.dirty and not blocked_backup.parent.exists()
    assert not list(blocked_backup.parent.parent.glob(".recovery-*"))

    backup = Path(window.property("editorBackupPath"))
    write_clip = audio.write_clip

    def fail_source(target, *args, **kwargs):
        if Path(target) == source:
            raise OSError("save test failure")
        return write_clip(target, *args, **kwargs)

    with patch.object(audio, "write_clip", side_effect=fail_source):
        click("sheetGo")
        until(lambda: not window.property("editorCloseWorking"))
    assert window.isVisible() and editor.dirty and backup.exists() and source.read_bytes() == before
    click("sheetGo")
    until(lambda: not window.isVisible())
    assert source.read_bytes() != before

    # Simulate audio already captured by the microphone when a clean recording is closed.
    window.show()
    editor._set_doc(audio.Doc.from_array(np.zeros((0, 1), np.float32), "New take"))
    editor._rec = {"bytes": bytearray(np.full(4800, 1.25, np.float32).tobytes()), "at": (0, 0)}
    backup = prompt(window.close)
    assert not editor.recording and editor.length == 4800
    click("sheetGo")
    until(lambda: not window.isVisible())
    verify_backup(backup, np.full((4800, 1), 1.25, np.float32))
    assert (home / "Music" / "Tempo Exports" / "New take.wav").is_file()

    reopened_file(source)
    editor.doc().path = str(source.with_suffix(".aiff"))
    edit()
    backup = prompt(window.close)
    click("sheetGo")
    until(lambda: not window.isVisible())
    assert backup.exists() and (home / "voice (2).wav").exists() and not source.with_suffix(".aiff").exists()

    window.show()
    backend.newProject("empty", "Close test")
    ids = {region["id"] for region in backend._p["regions"]}
    backend.importFiles([str(source)])
    until(lambda: any(region["id"] not in ids for region in backend._p["regions"]))
    rid = next(region["id"] for region in backend._p["regions"] if region["id"] not in ids)
    old_file = backend._r(rid)["file"]
    backend.editRegion(rid)
    until(lambda: editor.region == rid and not editor.busy)
    edit()
    click("edClose")
    backup = Path(window.property("editorBackupPath"))
    click("sheetGo")
    until(lambda: window.property("edSheet") == "")
    assert window.isVisible() and not editor.open and backend._r(rid)["file"] != old_file
    assert json.loads(backup.with_suffix(".json").read_text(encoding="utf-8"))["region"] == rid


def main():
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
    with tempfile.TemporaryDirectory(prefix="tempo-close-") as directory:
        home = Path(directory)
        os.environ.update(HOME=directory, XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"),
                          XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"))
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        (home / "Music").mkdir()
        import huginn_app

        warnings = []

        def message(_kind, _context, text):
            if "Tempo.qml:" in text or "TempoEditor.qml:" in text:
                warnings.append(text)
                print(text, file=sys.stderr)

        def run(engine):
            try:
                exercise(engine, home)
                assert not warnings, warnings
            except Exception:
                traceback.print_exc()
                QGuiApplication.exit(1)
            else:
                print("Tempo close prompts, save destinations and backups passed.")
                QGuiApplication.exit(0)

        class Engine(huginn_app.QQmlApplicationEngine):
            def load(self, *args):
                super().load(*args)
                QTimer.singleShot(0, lambda: run(self))

        huginn_app.QQmlApplicationEngine = Engine
        sys.argv = ["huginn_app.py", "tempo"]
        old_handler = qInstallMessageHandler(message)
        try:
            return huginn_app.main()
        finally:
            qInstallMessageHandler(old_handler)


if __name__ == "__main__":
    sys.exit(main())
