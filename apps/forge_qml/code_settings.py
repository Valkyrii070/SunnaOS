"""Forge: settings, extensions and shortcuts."""
import json
import os
import re
import shlex
import shutil
import threading
from pathlib import Path
from PySide6.QtCore import QKeyCombination, QStandardPaths, Qt, QTimer, Slot
from PySide6.QtGui import QKeySequence
import huginn_extensions as hx
import huginn_store
import huginn_textmate as tmg
import huginn_vscode as vsc

from .code_languages import ASSOCIATIONS, LANGS, STATE, grammar_languages


class SettingsMixin:
    # ---------------------------------------------------------------- remembering
    def _load_state(self) -> None:
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self._state = data if isinstance(data, dict) else {}
        self._recent = [r for r in self._state.get("recent", []) if isinstance(r, str)][:10]
        self._user = vsc.load_user()
        if not vsc.SETTINGS_FILE.exists():                         # what Code kept in its state before it had settings
            old = {"editor.formatOnSave": "formatOnSave", "files.trimTrailingWhitespace": "trimOnSave", "files.insertFinalNewline": "trimOnSave",
                   "editor.guides.indentation": "guides", "editor.occurrencesHighlight": "occurrences", "editor.minimap.enabled": "minimap", "editor.fontSize": "size"}
            self._user.update({k: self._state[v] for k, v in old.items() if v in self._state and vsc.clean(k, self._state[v]) is not None})
            if "wrap" in self._state:
                self._user["editor.wordWrap"] = "on" if self._state["wrap"] else "off"
        self._theme = self._state.get("theme") if isinstance(self._state.get("theme"), dict) else {}
        self._extension_recovery = ""
        if not self._demo:
            try:
                hx.recover()
            except OSError as err:
                self._extension_recovery = f"Couldn't recover an interrupted extension update. {err}"
        self._apply_settings()
        problem = self._extension_problem
        if problem and not self._demo:
            QTimer.singleShot(0, lambda: self.said.emit(problem, True))

    # ---------------------------------------------------------------- settings (VS Code's names; the project's lie over the user's)
    def setting(self, key: str, d=None):
        return vsc.value(key, self._user, self._proj, vsc.vs_ids_for(d.lang, LANGS) if d is not None and d.lang else ())

    def _apply_settings(self) -> None:
        """What a few settings are also kept as, for the window's own properties."""
        self._cfg_gen = getattr(self, "_cfg_gen", 0) + 1         # (each file's rules are worked out again when next asked)
        self._size = self.setting("editor.fontSize")
        self._wrap = self.setting("editor.wordWrap") == "on"
        self._minimap = bool(self.setting("editor.minimap.enabled"))
        self._hide = [k for k, v in self.setting("files.exclude").items() if v] + [p for p in vsc.excluded(self._proj) if p not in self.setting("files.exclude")]
        if self.setting("huginn.editor.grammars"):
            self._grammars()                                  # (the languages they bring, before files are told apart by them)
        ASSOCIATIONS[:] = vsc.associations(dict(self._user, **self._proj), LANGS) + list(self._ext_data()["types"])      # (your own come first)

    def _set_user(self, key: str, value) -> None:
        value = vsc.clean(key, value)
        if value is None:
            return
        if value == vsc.DEFAULTS.get(key):
            self._user.pop(key, None)                               # (the file holds only what differs from the defaults)
        else:
            self._user[key] = value
        if not self._demo:
            vsc.save_user(self._user)
        self._apply_settings()

    @Slot(str, "QVariant")
    def setSetting(self, key: str, value) -> None:
        """Change one of Code's own settings (the Settings page, and the commands that toggle one)."""
        if hasattr(value, "toVariant"):
            value = value.toVariant()
        if key not in vsc.KINDS:
            return
        if vsc.KINDS[key] == "numbers" and isinstance(value, str):
            value = [int(n) for n in re.findall(r"\d+", value)]
        if vsc.KINDS[key] == "globs" and isinstance(value, str):
            value = {line.strip(): True for line in value.splitlines() if line.strip()}
        if vsc.KINDS[key] == "int" and isinstance(value, str) and value.strip().lstrip("-").isdigit():
            value = int(value)
        self._set_user(key, value)
        self._files_cache = None
        if key == "files.exclude":
            self._soon.start()
        if key == "huginn.keymap":
            self.keysChanged.emit()
        self._changed()

    @Slot(str)
    def resetSetting(self, key: str) -> None:
        if key in vsc.DEFAULTS:
            self.setSetting(key, vsc.DEFAULTS[key])


    # ---------------------------------------------------------------- a VS Code colour theme, and what VS Code kept in the home

    @Slot(str, result=str)
    def importTheme(self, path: str) -> str:
        """Use a VS Code colour theme file (.json). Returns "" when it's in use, else why not."""
        path = path.replace("file://", "").strip()
        data = vsc.load_jsonc(path)
        if data is None:
            return "That file isn't there, or isn't a theme Code can read (a VS Code colour theme is a .json file)."
        got = vsc.theme(data, Path(path).stem)
        if not got:
            return "That file has no editor colours in it, so it isn't a colour theme."
        self._theme = got
        self._set_user("workbench.colorTheme", got["name"])
        self._keep()
        self._changed()
        return ""

    @Slot()
    def clearTheme(self) -> None:
        self._theme = {}
        self._set_user("workbench.colorTheme", "")
        self._keep()
        self._changed()

    # ---------------------------------------------------------------- extensions (huginn_extensions.py says what they can be)
    def _ext_data(self) -> dict:
        if getattr(self, "_ext", None) is None:
            errors = []
            self._ext = hx.gather(LANGS, errors=errors)
            self._extension_problem = "\n".join(filter(None, [self._extension_recovery, *errors]))
        return self._ext

    def _ext_changed(self) -> None:
        self._ext = None
        self._tm = None                                       # (their grammars too)
        self._apply_settings()
        self._read_project()
        self.keysChanged.emit()
        self._changed()

    # ---------------------------------------------------------------- colouring with VS Code's grammars (huginn_textmate.py)
    def _grammars(self):
        """The grammars there are: VS Code's own (that come with Forge), then those of the extensions switched on (a
        later one wins). Their languages Forge didn't know are added to LANGS."""
        if getattr(self, "_tm", None) is None:
            reg = tmg.Registry(read_json=lambda p: vsc.load_jsonc(p) or {})
            for row in hx.installed():
                if row["on"] and isinstance(row.get("manifest"), dict):
                    reg.add_extension(Path(row["folder"]), row["manifest"])
            grammar_languages(reg)
            self._tm = reg
            self._tm_gen = getattr(self, "_tm_gen", 0) + 1
        return self._tm

    def _tm_scope(self, lang: str, path: str = "", head: str = "") -> str:
        """The grammar to colour a file with ("" for Forge's own colouring): the one VS Code would pick for the
        file's name when that's the language it's open as (.tsx as TypeScript React), else the language's own."""
        if not self.setting("huginn.editor.grammars") or tmg.regex is None:
            return ""
        reg = self._grammars()
        lid = reg.language_for(path, head.split("\n", 1)[0]) if path and not path.startswith("untitled:") else ""
        if lid and (lang in ("Text", "") or vsc.language_name(lid, LANGS) == lang or (LANGS.get(lang) or ("",) * 5)[4] == lid):
            scope = reg.scope_for(lid)
            if scope:
                return scope
        info = LANGS.get(lang)
        for vid in ([info[4]] if info and len(info) > 4 and info[4] else []) + vsc.vs_ids_for(lang, LANGS):
            scope = reg.scope_for(vid)
            if scope:
                return scope
        return ""

    def _tm_rules(self):
        """A VS Code theme's own token rules, when one is in use (None: Forge's colours, by kind)."""
        t = self._theme or {}
        return t.get("rules") if t.get("name") and t.get("rules") else None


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
        """Bring the user's snippets, editor settings and key bindings over from VS Code's own folder. Returns what
        came, in words."""
        got = vsc.user_import(LANGS)
        if not got["found"]:
            return "VS Code's settings weren't found on this computer (they live in ~/.config/Code/User)."
        cfg = vsc.load_jsonc(Path(got["found"]) / "settings.json")
        took = 0
        for key in vsc.KINDS:
            if isinstance(cfg, dict) and key in cfg and key not in ("workbench.colorTheme", "huginn.keymap") and vsc.clean(key, cfg[key]) is not None:
                self._user[key] = vsc.clean(key, cfg[key])
                took += 1
        for block, rows in (cfg.items() if isinstance(cfg, dict) else ()):
            if block.startswith("[") and isinstance(rows, dict):
                keep = {k: v for k, v in rows.items() if k in vsc.KINDS and vsc.clean(k, v) is not None}
                if keep:
                    self._user[block] = keep
        if got["keys"]:
            self._user["huginn.keys"] = dict(self._user.get("huginn.keys") or {}, **got["keys"])
        if not self._demo:
            vsc.save_user(self._user)
        self._state["snippets"] = {lang: {k: list(v) for k, v in rows.items()} for lang, rows in got["snippets"].items()}
        count = sum(len(rows) for rows in got["snippets"].values())
        self._apply_settings()
        self._read_project()
        self._keep()
        self.keysChanged.emit()
        self._changed()
        parts = [f"{took} setting{'' if took == 1 else 's'}", f"{count} snippet{'' if count == 1 else 's'}", f"{len(got['keys'])} key binding{'' if len(got['keys']) == 1 else 's'}"]
        note = f" Its colour theme, {got['theme']}, lives inside an extension: import the theme's .json file to use it." if got["theme"] else ""
        return "Brought from VS Code: " + ", ".join(parts) + "." + note

    # ---------------------------------------------------------------- keyboard shortcuts you choose

    @Slot(str, str)
    def setKey(self, command: str, sequence: str) -> None:
        """Give a command a shortcut of your own ("" for none)."""
        command, sequence = command.strip()[:120], sequence.strip()[:60]
        if not command:
            return
        if sequence and QKeySequence(sequence).isEmpty():
            return
        own = dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}
        own[command] = QKeySequence(sequence).toString() if sequence else ""
        self._user["huginn.keys"] = own
        if not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

    @Slot(str)
    def resetKey(self, command: str) -> None:
        own = dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}
        if own.pop(command, None) is not None:
            if own:
                self._user["huginn.keys"] = own
            else:
                self._user.pop("huginn.keys", None)
            if not self._demo:
                vsc.save_user(self._user)
            self.keysChanged.emit()

    @Slot()
    def resetKeys(self) -> None:
        if self._user.pop("huginn.keys", None) is not None and not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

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
        """Code's own settings.json, to edit by hand (made with what's set now if it isn't there yet)."""
        if not vsc.SETTINGS_FILE.exists() and not self._demo:
            vsc.save_user(self._user)
        self.openFile(str(vsc.SETTINGS_FILE), True)

    def _keep(self) -> None:
        if self._demo:
            return
        first = self._roots[0] if self._roots else self._root       # (a workspace is remembered under its first folder)
        if first:
            inside = tuple(str(r) for r in (self._roots or [first]))
            self._state.setdefault("projects", {})[str(first)] = {"open": [d.path for d in self._docs], "at": self._at, "dirs": sorted(self._open_dirs)[:200],
                                                                 "places": {p: a for p, a in self._places.items() if p.startswith(inside)},
                                                                 "breakpoints": {k: v for k, v in self._dbg.all_breakpoints().items() if k.startswith(inside)},
                                                                 "debug": self._dbg.saved()}
            spaces = self._state.setdefault("spaces", {}) if isinstance(self._state.get("spaces", {}), dict) else {}
            if len(self._roots) > 1:
                spaces[str(first)] = [str(r) for r in self._roots[1:]]
            else:
                spaces.pop(str(first), None)
        self._state.update(recent=self._recent, size=self._size, wrap=self._wrap, minimap=self._minimap, last=(self._space_file if self._space_file and Path(self._space_file).is_file() else str(first)) if first else "", theme=self._theme)
        try:
            import huginn_store
            huginn_store.write_json(STATE, self._state, mode=None)
        except OSError:
            pass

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
        d.text = d.text.replace("    s = score(sky)", "    s = score(sky)  # one number for the window")
        self._changed()
