"""Forge: settings, extensions and shortcuts."""
import os
import shlex
import shutil
import threading
from pathlib import Path
from PySide6.QtCore import QKeyCombination, QStandardPaths, Qt, Slot
from PySide6.QtGui import QKeySequence
import huginn_extensions as hx
import huginn_store
import huginn_vscode as vsc

from .workspace_fields import workspace_field


def normalize_key(sequence):
    key = QKeySequence(sequence)
    if sequence and key.isEmpty():
        return None
    return key.toString()


class SettingsMixin:
    _demo = workspace_field("_demo")
    _docs = workspace_field("_docs")
    _at = workspace_field("_at")
    _root = workspace_field("_root")
    _roots = workspace_field("_roots")
    _open_dirs = workspace_field("_open_dirs")
    _tree = workspace_field("_tree")
    _files_cache = workspace_field("_files_cache")
    _shut_roots = workspace_field("_shut_roots")
    _space_file = workspace_field("_space_file")
    _places = workspace_field("_places")
    _closed = workspace_field("_closed")
    _state = workspace_field("_state")
    _recent = workspace_field("_recent")
    _user = workspace_field("_user")
    _proj = workspace_field("_proj")
    _hide = workspace_field("_hide")
    _theme = workspace_field("_theme")
    _extension_recovery = workspace_field("_extension_recovery")
    _extension_problem = workspace_field("_extension_problem")
    _cfg_gen = workspace_field("_cfg_gen")
    _size = workspace_field("_size")
    _wrap = workspace_field("_wrap")
    _minimap = workspace_field("_minimap")
    _ext = workspace_field("_ext")
    _tm = workspace_field("_tm")
    _tm_gen = workspace_field("_tm_gen")

    # ---------------------------------------------------------------- remembering
    def _load_state(self) -> None:
        return self._workspace._load_state()

    # ---------------------------------------------------------------- settings (VS Code's names; the project's lie over the user's)
    def setting(self, key: str, d=None):
        return self._workspace.setting(key, d)

    def _apply_settings(self) -> None:
        return self._workspace._apply_settings()

    def _set_user(self, key: str, value) -> None:
        return self._workspace._set_user(key, value)

    @Slot(str, "QVariant")
    def setSetting(self, key: str, value) -> None:
        return self._workspace.setSetting(key, value.toVariant() if hasattr(value, "toVariant") else value)

    @Slot(str)
    def resetSetting(self, key: str) -> None:
        return self._workspace.resetSetting(key)


    # ---------------------------------------------------------------- a VS Code colour theme, and what VS Code kept in the home

    @Slot(str, result=str)
    def importTheme(self, path: str) -> str:
        return self._workspace.importTheme(path)

    @Slot()
    def clearTheme(self) -> None:
        return self._workspace.clearTheme()

    # ---------------------------------------------------------------- extensions (huginn_extensions.py says what they can be)
    def _ext_data(self) -> dict:
        return self._workspace._ext_data()

    def _ext_changed(self) -> None:
        return self._workspace._ext_changed()

    # ---------------------------------------------------------------- colouring with VS Code's grammars (huginn_textmate.py)
    def _grammars(self):
        return self._workspace._grammars()

    def _tm_scope(self, lang: str, path: str = "", head: str = "") -> str:
        return self._workspace._tm_scope(lang, path, head)

    def _tm_rules(self):
        return self._workspace._tm_rules()


    @staticmethod
    def _installed_extension_message(row: dict) -> str:
        return f"Installed “{row['name']}”: {row['takes']}." + (f" Left out: {row['leaves']}." if row["leaves"] else "")

    @Slot(str, result=str)
    def installExtension(self, path: str) -> str:
        """Install a .vsix file (or an extension's folder). Returns what happened, in words; "" for nothing typed."""
        if not path.strip():
            return ""
        try:
            row = hx.install(path)
        except (ValueError, OSError) as err:
            return str(err)
        self._ext_changed()
        return self._installed_extension_message(row)

    @Slot(str)
    def installExtensionInBackground(self, path: str) -> None:
        if not path.strip():
            return

        def go():
            try:
                row = hx.install(path)
            except (ValueError, OSError) as err:
                self._back.emit(lambda text=str(err): self.said.emit(text, True))
                return

            def done():
                self._ext_changed()
                self.extensionInstalled.emit()
                self.said.emit(self._installed_extension_message(row), False)

            self._back.emit(done)

        threading.Thread(target=go, daemon=True).start()

    @Slot(str)
    def removeExtension(self, ident: str) -> None:
        try:
            removed = hx.remove(ident)
        except (huginn_store.Damaged, OSError) as err:
            self.said.emit(f"Couldn't finish removing the extension. {err}", True)
            self._ext_changed()
            return
        if removed:
            if self._theme.get("ext") == ident:
                self.clearTheme()
            self._ext_changed()

    @Slot(str, bool)
    def setExtensionOn(self, ident: str, on: bool) -> None:
        if any(row["id"] == ident for row in hx.installed()):
            try:
                hx.set_on(ident, on)
            except (huginn_store.Damaged, OSError) as err:
                self.said.emit(f"Couldn't save the extension setting. {err}", True)
            self._ext_changed()

    @Slot(str, str, result=str)
    def useExtensionTheme(self, ident: str, label: str) -> str:
        row = next((t for t in self._ext_data()["themes"] if t["ext"] == ident and t["label"] == label), None)
        if row is None:
            return "That theme isn't installed any more."
        why = self.importTheme(row["path"])
        if not why:
            self._theme = dict(self._theme, name=label, ext=ident)
            self._set_user("workbench.colorTheme", label)
            self._keep()
            self._changed()
        return why

    @Slot(int)
    def runExtensionCommand(self, index: int) -> None:
        """An extension's own command: its line, with ${file} and the rest filled in, typed into the terminal."""
        rows = self._ext_data()["commands"]
        if 0 <= index < len(rows):
            missing = []
            known = {k: shlex.quote(str(v)) for k, v in self._vs_vars().items()}       # (a file's name is one word to the shell, whatever is in it)
            line = vsc.substitute(rows[index]["run"], known, None, missing)
            if missing:
                self.said.emit(f"“{rows[index]['title']}” asks for {missing[0]}, which Forge can't answer.", True)
                return
            if not self._trusted(f"The extension command “{rows[index]['title']}”", rows[index]["run"], lambda: self.runExtensionCommand(index)):
                return
            self.run(line)

    @Slot(str)
    def searchExtensions(self, query: str) -> None:
        """Ask the Open VSX registry; the answer comes back as extensionsFound."""
        if self._demo:
            self.extensionsFound.emit([], "")
            return

        def go():
            try:
                rows, why = hx.search(query), ""
            except ValueError as err:
                rows, why = [], str(err)
            self._back.emit(lambda: self.extensionsFound.emit(rows, why))
        threading.Thread(target=go, daemon=True).start()

    @Slot(str, str)
    def fetchExtension(self, namespace: str, name: str) -> None:
        """Fetch an extension from Open VSX and install its data part."""
        if self._demo:
            self.said.emit(f"Would fetch {namespace}.{name} from Open VSX.", False)
            return
        self.said.emit(f"Fetching {namespace}.{name}…", False)

        def go():
            try:
                row = hx.fetch(namespace, name)
                text, bad = self._installed_extension_message(row), False
            except ValueError as err:
                text, bad = str(err), True
            except (OSError, KeyError, TypeError) as err:          # (never a thread dying with "Fetching…" left up)
                text, bad = f"That extension couldn't be installed: {err}", True
            self._back.emit(lambda: (None if bad else self._ext_changed(), self.said.emit(text, bad)))
        threading.Thread(target=go, daemon=True).start()


    @Slot(result=str)
    def importFromVSCode(self) -> str:
        return self._workspace.importFromVSCode()

    # ---------------------------------------------------------------- keyboard shortcuts you choose

    @Slot(str, str)
    def setKey(self, command: str, sequence: str) -> None:
        return self._workspace.setKey(command, sequence)

    @Slot(str)
    def resetKey(self, command: str) -> None:
        return self._workspace.resetKey(command)

    @Slot()
    def resetKeys(self) -> None:
        return self._workspace.resetKeys()

    @Slot(int, int, result=str)
    def keyName(self, key: int, modifiers: int) -> str:
        """What a key press is called ("Ctrl+Shift+K"); "" for a modifier on its own."""
        idle = (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_unknown, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R)
        if key <= 0 or key in tuple(k.value for k in idle):
            return ""
        all_mods = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        try:
            return QKeySequence(QKeyCombination(Qt.KeyboardModifier(modifiers & all_mods.value), Qt.Key(key))).toString()
        except (ValueError, TypeError):
            return ""

    @Slot()
    def openSettingsFile(self) -> None:
        return self._workspace.openSettingsFile()

    def _keep(self) -> None:
        return self._workspace._keep()

    def _restore_last(self, keep_docs: bool = True) -> None:
        last = self._state.get("last")
        if last and (Path(last).is_dir() or (last.endswith(".code-workspace") and Path(last).is_file())):
            self.openFolder(last, restore=keep_docs)

    def _demo_fill(self) -> None:
        # one per person (/tmp is shared: another account's demo folder there can't be cleared or written into)
        demo = Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation)) / f"huginn-code-demo-{os.getuid()}" / "aurora-watch"
        shutil.rmtree(demo, ignore_errors=True)
        (demo / "aurora").mkdir(parents=True)
        (demo / "tests").mkdir()
        (demo / "README.md").write_text("# Aurora Watch\n\nTells you when the northern lights are worth going out for.\n\n```\npython3 -m aurora --city Tromsø\n```\n", encoding="utf-8")
        (demo / "aurora" / "__init__.py").write_text('"""Aurora Watch."""\n__version__ = "0.3.0"\n', encoding="utf-8")
        (demo / "aurora" / "forecast.py").write_text('''"""Is tonight worth it? A score from the Kp index, the clouds and how dark it is."""
from dataclasses import dataclass

DARK_HOURS = range(20, 24)


@dataclass
class Sky:
    kp: float          # geomagnetic activity, 0 to 9
    clouds: int        # percent
    hour: int


def score(sky: Sky) -> int:
    """0 to 100: how likely you'll see it."""
    if sky.hour not in DARK_HOURS:
        return 0
    base = min(sky.kp / 6, 1.0) * 100
    return round(base * (1 - sky.clouds / 100))


def advice(sky: Sky) -> str:
    s = score(sky)
    if s > 60:
        return f"Go now: {s}% chance"
    return "Stay in tonight" if s < 20 else f"Maybe later ({s}%)"
''', encoding="utf-8")
        (demo / "tests" / "test_forecast.py").write_text("from aurora.forecast import Sky, score\n\n\ndef test_cloudy():\n    assert score(Sky(kp=5, clouds=100, hour=22)) == 0\n", encoding="utf-8")
        (demo / "pyproject.toml").write_text('[project]\nname = "aurora-watch"\nversion = "0.3.0"\n', encoding="utf-8")
        self.openFolder(str(demo), restore=False)
        self._open_dirs.update({str(demo / "aurora"), str(demo / "tests")})
        self._build_tree()
        self.openFile(str(demo / "aurora" / "forecast.py"))
        self.openFile(str(demo / "README.md"))
        self.select(0)
        self._branch, self._git = "main", True
        self._changes = [{"path": "aurora/forecast.py", "x": " ", "y": "M", "kind": "changed", "staged": False, "unstaged": True},
                         {"path": "tests/test_forecast.py", "x": "?", "y": "?", "kind": "new", "staged": False, "unstaged": True}]
        d = self._docs[0]
        d.marks = {14: "mod", 15: "mod", 22: "add", 23: "add"}
        d.problems = [{"line": 17, "col": 11, "endLine": 17, "endCol": 15, "severity": 2, "message": "'base' could be negative when kp is below zero", "source": "demo"}]
        self.edit(0, d.text.replace("    s = score(sky)", "    s = score(sky)  # one number for the window"))
        self._changed()
