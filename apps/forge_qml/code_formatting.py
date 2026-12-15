"""Forge: editor configuration and save rules."""
import os
import time
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more
import huginn_vscode as vsc

from .code_languages import LANGS
from .code_document import Doc, indent_of


class FormattingMixin:
    # ---------------------------------------------------------------- the project's own rules (.editorconfig)
    def _config(self, d: Doc) -> dict:
        """The rules for this file, in .editorconfig's words: Code's settings (the project's .vscode/settings.json
        over the user's, the language's block first), then the project's .editorconfig over those. Worked out once
        until a setting or a file on disk changes (the window asks after every change it hears of)."""
        key = (getattr(self, "_cfg_gen", 0), d.path, d.lang, self._ec_stamp(d.path))
        if getattr(d, "cfg_cache", (None,))[0] != key:
            d.cfg_cache = (key, self._config_now(d))
        return dict(d.cfg_cache[1])

    _stamps: dict = {}

    @classmethod
    def _ec_stamp(cls, path: str) -> tuple:
        """When each .editorconfig above a file was last changed (a few looks at the folders, not reading them; looked
        at again after half a second)."""
        if path.startswith("untitled:"):
            return ()
        got = cls._stamps.get(path)
        if got is not None and time.monotonic() - got[0] < 0.5:
            return got[1]
        out, here = [], Path(path).parent
        for _ in range(24):
            try:
                st = os.stat(here / ".editorconfig")
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
            if here.parent == here:
                break
            here = here.parent
        if len(cls._stamps) > 500:
            cls._stamps.clear()
        cls._stamps[path] = (time.monotonic(), tuple(out))
        return tuple(out)

    def _config_now(self, d: Doc) -> dict:
        ids = vsc.vs_ids_for(d.lang, LANGS) if d.lang else ()
        get = lambda key: vsc.value(key, self._user, self._proj, ids)                     # noqa: E731
        cfg = {"trim_trailing_whitespace": "true" if get("files.trimTrailingWhitespace") else "false", "insert_final_newline": "true" if get("files.insertFinalNewline") else "false",
               "format_on_save": "true" if get("editor.formatOnSave") else "false", "tab_width": str(get("editor.tabSize"))}
        cfg.update({k: v for k, v in vsc.editor_config(self._proj, ids).items() if k in ("end_of_line",)})
        try:
            own = more.editorconfig_for(d.path) if not d.path.startswith("untitled:") else {}
        except (OSError, ValueError, RecursionError):
            own = {}
        cfg["_own"], cfg["_file"] = bool(own.get("indent_style") or own.get("indent_size")), bool(own)
        cfg.update(own)
        return cfg

    def _unit(self, d: Doc) -> str:
        """What one level of indentation is in this file: what the project's .editorconfig says, else what the file
        already does (unless told not to look), else the setting: so many spaces, or a tab."""
        cfg = self._config(d)
        if cfg.get("_own"):
            unit = more.editorconfig_unit(cfg)
            if unit:
                return unit
        found = ""
        if self.setting("editor.detectIndentation", d):        # (looked at again a while after the text changes, not at each key)
            got, now = getattr(d, "indent_cache", None), time.monotonic()
            if got is None or got[0] != getattr(self, "_cfg_gen", 0) or (got[1] != d.version and (len(d.text) < 50_000 or now - got[2] > 2.0)):
                got = (getattr(self, "_cfg_gen", 0), d.version, now, indent_of(d.text))
                d.indent_cache = got
            found = got[3]
        return found or (" " * int(self.setting("editor.tabSize", d)) if self.setting("editor.insertSpaces", d) else "\t")

    def _tab_width(self, d: Doc) -> int:
        cfg = self._config(d)
        try:
            w = int(cfg.get("tab_width") or (cfg.get("indent_size") if cfg.get("indent_size") != "tab" else 0) or 4)
            return w if 1 <= w <= 16 else 4
        except ValueError:
            return 4

    # ---------------------------------------------------------------- tidy when saving
    def _tidy_before_save(self, i: int) -> None:
        d = self._docs[i]
        cfg = self._config(d)
        trim, final = cfg.get("trim_trailing_whitespace") == "true", cfg.get("insert_final_newline") == "true"
        if (trim or final) and not d.read_only and not d.binary:
            tidy = more.trim_text(d.text, d.lang, trim, final)
            if tidy != d.text:
                # the smallest change: only the lines that differ, so the cursor and undo stay where they are
                old, new = d.text.split("\n"), tidy.split("\n")
                edits, starts = [], [0]
                for l in old:
                    starts.append(starts[-1] + len(l) + 1)
                for k in range(min(len(old), len(new))):
                    if old[k] != new[k]:
                        edits.append([starts[k], starts[k] + len(old[k]), new[k]])
                if len(new) > len(old):
                    edits.append([len(d.text), len(d.text), "\n" + "\n".join(new[len(old):]) if d.text else "\n".join(new[len(old):])])
                elif len(new) < len(old):
                    edits.append([starts[len(new)] - 1, len(d.text), ""])
                self._edit_text(i, edits)

    @Slot(str, bool)
    def setOption(self, key: str, on: bool) -> None:
        for name in {"formatOnSave": ("editor.formatOnSave",), "trimOnSave": ("files.trimTrailingWhitespace", "files.insertFinalNewline"),
                     "guides": ("editor.guides.indentation",), "occurrences": ("editor.occurrencesHighlight",)}.get(key, ()):
            self.setSetting(name, bool(on))


    # ---------------------------------------------------------------- the minimap
    @Slot(bool)
    def setMinimap(self, on: bool) -> None:
        self._set_user("editor.minimap.enabled", bool(on))
        self._keep()
        self._changed()
