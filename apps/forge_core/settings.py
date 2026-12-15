"""Workspace state and the user, project and language layers of editor settings."""
import json
import re
from pathlib import Path

import huginn_extensions as hx
import huginn_textmate as tmg
import huginn_vscode as vsc

from .languages import ASSOCIATIONS, LANGS, STATE, grammar_languages

# Keep one schema for the preference page and the VS Code importer.
SETTINGS = vsc.SCHEMA


class SettingsMixin:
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
            self.loop.post(lambda: self.said.emit(problem, True))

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

    def setSetting(self, key: str, value) -> None:
        """Change one of Code's own settings (the Settings page, and the commands that toggle one)."""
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
            self.refreshRequested.emit()
        if key == "huginn.keymap":
            self.keysChanged.emit()
        self._changed()

    def resetSetting(self, key: str) -> None:
        if key in vsc.DEFAULTS:
            self.setSetting(key, vsc.DEFAULTS[key])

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

    def clearTheme(self) -> None:
        self._theme = {}
        self._set_user("workbench.colorTheme", "")
        self._keep()
        self._changed()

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

    def setKey(self, command: str, sequence: str) -> None:
        """Give a command a shortcut of your own ("" for none)."""
        command, sequence = command.strip()[:120], sequence.strip()[:60]
        if not command:
            return
        sequence = self.normalize_key(sequence)
        if sequence is None:
            return
        own = dict(self._user.get("huginn.keys") or {}) if isinstance(self._user.get("huginn.keys"), dict) else {}
        own[command] = sequence
        self._user["huginn.keys"] = own
        if not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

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

    def resetKeys(self) -> None:
        if self._user.pop("huginn.keys", None) is not None and not self._demo:
            vsc.save_user(self._user)
        self.keysChanged.emit()

    def openSettingsFile(self) -> None:
        """Code's own settings.json, to edit by hand (made with what's set now if it isn't there yet)."""
        if not vsc.SETTINGS_FILE.exists() and not self._demo:
            vsc.save_user(self._user)
        self.fileRequested.emit(str(vsc.SETTINGS_FILE), True)

    def _keep(self) -> None:
        if self._demo:
            return
        first = self._roots[0] if self._roots else self._root       # (a workspace is remembered under its first folder)
        if first:
            inside = tuple(str(r) for r in (self._roots or [first]))
            self._state.setdefault("projects", {})[str(first)] = {"open": [d.path for d in self._docs], "at": self._at, "dirs": sorted(self._open_dirs)[:200],
                                                                 "places": {p: a for p, a in self._places.items() if p.startswith(inside)},
                                                                 "breakpoints": {k: v for k, v in self.breakpoints().items() if k.startswith(inside)},
                                                                 "debug": self.debug_settings()}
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

    def _get_settings(self) -> list:
        rows = []
        for key, group, kind, default, title, about, choices in SETTINGS:
            now = vsc.value(key, self._user, self._proj)
            shown = ", ".join(str(n) for n in now) if kind == "numbers" else "\n".join(k for k, v in now.items() if v) if kind == "globs" else now
            rows.append({"key": key, "group": group, "kind": kind, "title": title, "about": about, "value": shown, "choices": list(choices) if kind == "choice" else [],
                         "choiceLabels": vsc.CHOICE_LABELS.get(key, {}),
                         "low": choices[0] if kind == "int" else 0, "high": choices[1] if kind == "int" else 0, "where": vsc.where_set(key, self._user, self._proj),
                         "changed": key in self._user})
        return rows

    def _get_keys(self) -> dict:
        """{command name: key sequence} for the commands whose shortcut isn't Code's own: VS Code's, when that keymap is
        chosen, and over those the ones you set yourself ("" takes a command's shortcut away)."""
        preset = dict(vsc.VSCODE_KEYMAP) if self.setting("huginn.keymap") == "VS Code" else {}
        preset.update(self._ext_data()["keys"])                    # (an extension's key bindings; your own lie over them)
        own = self._user.get("huginn.keys")
        preset.update({str(k): str(v) for k, v in own.items() if isinstance(v, str)} if isinstance(own, dict) else {})
        return preset

    def setOption(self, key: str, on: bool) -> None:
        for name in {"formatOnSave": ("editor.formatOnSave",), "trimOnSave": ("files.trimTrailingWhitespace", "files.insertFinalNewline"),
                     "guides": ("editor.guides.indentation",), "occurrences": ("editor.occurrencesHighlight",)}.get(key, ()):
            self.setSetting(name, bool(on))

    def setMinimap(self, on: bool) -> None:
        self._set_user("editor.minimap.enabled", bool(on))
        self._keep()
        self._changed()

    def setSize(self, n: int) -> None:
        self._set_user("editor.fontSize", max(9, min(32, n)))
        self._keep()
        self._changed()

    def setWrap(self, on: bool) -> None:
        self._set_user("editor.wordWrap", "on" if on else "off")
        self._keep()
        self._changed()

    def toggle_option(self, name):
        self.setOption(name, not self.options()[name])

    def options(self):
        return {"formatOnSave": bool(self.setting("editor.formatOnSave")), "trimOnSave": bool(self.setting("files.trimTrailingWhitespace")),
                "guides": bool(self.setting("editor.guides.indentation")), "occurrences": bool(self.setting("editor.occurrencesHighlight")),
                "sticky": bool(self.setting("editor.stickyScroll.enabled")), "folding": bool(self.setting("editor.folding")),
                "inlay": bool(self.setting("editor.inlayHints.enabled")), "inlineValues": bool(self.setting("debug.inlineValues")),
                "brackets": bool(self.setting("editor.bracketPairColorization.enabled")), "lens": bool(self.setting("editor.codeLens")), "grammars": f"on{getattr(self, '_tm_gen', 0)}" if self.setting("huginn.editor.grammars") else "", "ligatures": bool(self.setting("editor.fontLigatures")), "semantic": bool(self.setting("editor.semanticHighlighting.enabled")), "rulers": self.setting("editor.rulers"),
                "autoSave": self.setting("files.autoSave"), "history": bool(self.setting("huginn.localHistory")),
                "keymap": self.setting("huginn.keymap"), "zenNoNumbers": bool(self.setting("zenMode.hideLineNumbers"))}

    def toggle_minimap(self):
        self.setMinimap(not self._minimap)

    def toggle_wrap(self):
        self.setWrap(not self._wrap)

    def change_size(self, delta):
        self.setSize(self._size + delta)
