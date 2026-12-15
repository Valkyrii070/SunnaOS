"""Forge: project symbols and large file outlines."""
import os
import re
import threading
import time
from pathlib import Path
from PySide6.QtCore import QTimer, Slot
import huginn_code_more as more

from .code_languages import language_of, rank_symbols
from .code_document import Doc
from forge_core.search_files import list_files


class SymbolsMixin:
    SYMBOL_SHAPES = {"Python": r"^\s*(?:async\s+)?(def|class)\s+(\w+)", "JavaScript": r"^\s*(?:export\s+)?(?:async\s+)?(function|class)\s+(\w+)",
                     "TypeScript": r"^\s*(?:export\s+)?(?:async\s+)?(function|class|interface|type|enum)\s+(\w+)", "Go": r"^(func|type)\s+(?:\([^)]*\)\s*)?(\w+)",
                     "Rust": r"^\s*(?:pub\s+)?(fn|struct|enum|trait|impl|mod)\s+(\w+)", "C": r"^(\w[\w\s\*]*?)\s+\**(\w+)\s*\([^;]*$", "C++": r"^(\w[\w\s\*:<>]*?)\s+\**([\w:~]+)\s*\([^;]*$",
                     "Shell": r"^\s*(function\s+)?(\w+)\s*\(\)", "Markdown": r"^(#{1,6})\s+(.+)", "QML": r"^\s*(function|property\s+\w+|signal)\s+(\w+)", "Java": r"^\s*(?:public|private|protected)?\s*(?:static\s+)?(class|interface|enum|void|\w+)\s+(\w+)\s*[({]",
                     # the game engines' languages: Godot's scripts and shaders, C# (Godot .NET, and any), GLSL and HLSL, Lua
                     "GDScript": r"^\s*(?:static\s+)?(func|class|class_name|signal|enum)\s+(\w+)",
                     "C#": r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|override|virtual|abstract|sealed|partial|async|readonly|unsafe|new|extern)\s+)*"
                           r"(?!return\b|new\b|else\b|if\b|while\b|for\b|foreach\b|switch\b|using\b|throw\b|await\b|yield\b|var\b|case\b|lock\b|catch\b)"
                           r"(class|struct|interface|enum|record|[\w<>\[\],.?]+)\s+(\w+)\s*(?:<[^>]*>)?\s*[({:]",
                     "Godot Shader": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "GLSL": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b|layout\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "HLSL": r"^\s*(?!return\b|else\b|if\b|while\b|for\b|switch\b)(\w+)\s+(\w+)\s*\([^;]*$",
                     "Lua": r"^\s*(?:local\s+)?(function)\s+([\w.:]+)"}
    TYPE_WORDS = {"class", "struct", "interface", "enum", "record", "func", "class_name", "signal", "function", "def", "fn", "trait", "impl", "mod", "type", "heading"}

    @Slot(int, result="QVariantList")
    def symbols(self, i: int) -> list:
        """Functions, classes and headings in tab i, found by their shape (the language server's list when it has one)."""
        if not 0 <= i < len(self._docs):
            return []
        return self._symbols_of(self._docs[i].text, self._docs[i].lang)[:500]

    # ---------------------------------------------------------------- Go to Symbol in the Project (Ctrl+T)
    SYMBOL_FILES = 8000                                       # files read for it, at most
    SYMBOL_BYTES = 2 * 1024 * 1024                            # a file bigger than this is left out (generated, or data)

    @Slot(str, result="QVariantList")
    def projectSymbols(self, query: str) -> list:
        """Functions, classes, signals and the rest across the project's files, matched as you type. The list is made
        in the background the first time (and again after a minute, when asked), keeping each file's symbols until
        the file changes; the files open here count as they are now, saved or not."""
        if self._root is None:
            return []
        if getattr(self, "_psyms", None) is None or time.monotonic() - getattr(self, "_psyms_at", 0) > 60:
            self._index_symbols()
        items = list(getattr(self, "_psyms", None) or [])
        opened = {d.path: d for d in self._docs}
        if opened:
            items = [it for it in items if it["path"] not in opened]
            for d in self._docs:
                if d.path and self._root and d.lang in self.SYMBOL_SHAPES:
                    rel = self._name_of(d.path)
                    items += [{"name": x["name"], "kind": x["kind"], "rel": rel, "path": d.path, "line": x["line"]} for x in self._symbols_of(d.text, d.lang)]
        return rank_symbols(query, items)


    def _index_symbols(self) -> None:
        if getattr(self, "_psyms_busy", False):
            return
        self._psyms_busy, self._psyms_at = True, time.monotonic()
        cache = dict(getattr(self, "_psyms_cache", {}))
        tops = self._root_names() if len(self._roots) >= 2 else {"": self._root}

        def work():
            absolute = {}
            for name, top in tops.items():
                for f in list_files(Path(top)):
                    absolute[f"{name}/{f}" if name else f] = str(Path(top) / f)
            out, keep, seen = [], {}, 0
            for rel in absolute:
                lang = language_of(rel)
                if lang not in self.SYMBOL_SHAPES or lang == "Markdown":
                    continue
                path = absolute[rel]
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_size > self.SYMBOL_BYTES:
                    continue
                seen += 1
                if seen > self.SYMBOL_FILES:
                    break
                key = (path, st.st_mtime_ns, st.st_size)
                got = cache.get(key)
                if got is None:
                    try:
                        with open(path, encoding="utf-8", errors="replace") as f:
                            text = f.read()
                    except OSError:
                        continue
                    got = [(x["name"], x["kind"], x["line"]) for x in self._symbols_of(text, language_of(path, text[:4000]))]
                keep[key] = got
                out += [{"name": n, "kind": k, "rel": rel, "path": path, "line": ln} for n, k, ln in got]

            def land():
                self._psyms, self._psyms_cache, self._psyms_busy = out, keep, False
                self.projectSymbolsReady.emit()
            self._back.emit(land)
        threading.Thread(target=work, daemon=True).start()

    @classmethod
    def _symbols_of(cls, text: str, lang: str) -> list:
        pat = cls.SYMBOL_SHAPES.get(lang)
        if not pat:
            return []
        rx, out = re.compile(pat), []
        for n, line in enumerate(text.split("\n")):
            m = rx.match(line)
            if m:
                kind = m.group(1).strip()
                if lang in ("C#", "Godot Shader", "GLSL", "HLSL") and kind not in cls.TYPE_WORDS:
                    kind = "property" if lang == "C#" and "(" not in m.group(0) else "function"   # (before the name: the type it gives)
                out.append({"name": m.group(2).strip(), "kind": "heading" if lang == "Markdown" else kind.split()[0], "line": n, "depth": (len(line) - len(line.lstrip())) // 4 if lang != "Markdown" else len(kind) - 1})
        return out                                            # (all of them: breadcrumbs and sticky lines need the 501st too)

    # ---------------------------------------------------------------- a big file's outline and folds, worked out beside the window
    FAR = 300_000                                             # characters: past this, they're worked out in another thread

    def _far(self, d: Doc, what: str, fn, now: bool = False):
        """What fn(text) gives for d's text now: at once for an ordinary file (or when something you did needs it
        now); for a big one the last answer serves (none, at first) while the new one is worked out in another thread,
        and the window is told when it's ready, so it never waits on a long file."""
        got = getattr(d, "far_" + what, None)
        if got is not None and got[0] == d.version:
            return got[1]
        if len(d.text) < self.FAR or now:
            res = fn(d.text)
            setattr(d, "far_" + what, (d.version, res))
            return res
        if time.monotonic() - getattr(d, "changed_at", 0) < 0.6:  # typing: worked out in the next pause, not while keys come
            if not getattr(d, "far_poke", False):
                d.far_poke = True
                QTimer.singleShot(700, lambda d=d: self._far_poke(d))
            return got[1] if got else []
        busy = d.__dict__.setdefault("far_busy", {})
        if what in busy:
            busy[what] = fn                                   # (asked again meanwhile: once more after this one)
            return got[1] if got else []
        busy[what] = None
        version, text = d.version, d.text

        def work():
            try:
                res = fn(text)
            except Exception:                                  # (whatever goes wrong there, the window carries on)
                res = None
            self._far_done.emit((d, what, version, res))
        threading.Thread(target=work, daemon=True).start()
        return got[1] if got else []

    def _far_poke(self, d: Doc) -> None:
        d.far_poke = False
        if d in self._docs:
            self.farDone.emit(self._docs.index(d))               # (the window asks again: now, or after the next pause)

    def _far_back(self, pack) -> None:
        d, what, version, res = pack
        again = getattr(d, "far_busy", {}).pop(what, None)
        if res is not None:
            setattr(d, "far_" + what, (version, res))
        if d in self._docs:
            if again is not None and version != d.version:
                self._far(d, what, again)
            elif res is not None:
                self.farDone.emit(self._docs.index(d))

    def _scoped_for(self, i: int) -> list:
        d = self._docs[i]
        lang = d.lang
        return self._far(d, "scoped", lambda text: more.scopes(text, self._symbols_of(text, lang)))
