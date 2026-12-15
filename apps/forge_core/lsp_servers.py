"""Forge: language servers and diagnostics."""
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path
from forge_core import build as hb

from .languages import LANGS, LSP_RESTARTS
from .lsp_text import doc_text
from .process import Process


class LanguageServersMixin:
    LINT_FAR = ("import sys, json\ntext = sys.stdin.buffer.read().decode('utf-8', 'surrogatepass')\ntry:\n"
                "    compile(text, sys.argv[1], 'exec', dont_inherit=True)\n    print('[]')\nexcept SyntaxError as e:\n"
                "    print(json.dumps([e.lineno or 1, e.offset or 1, e.msg]))\nexcept (ValueError, RecursionError, MemoryError):\n    print('null')\n")

    def _lsp_root(self, d) -> Path:
        path = Path(d.path).resolve()
        roots = self._roots or ([self._root] if self._root else [])
        return max((r for r in roots if path.is_relative_to(r)), key=lambda r: len(r.parts), default=path.parent).resolve()

    def _lsp_allowed(self, root: Path) -> bool:
        decisions = self._state.get("lsp_trust")
        if isinstance(decisions, dict) and str(root) in decisions:
            return decisions[str(root)] is True
        if root in getattr(self, "_lsp_deferred", set()):
            return False
        if not self._lsp_trust_wait and not getattr(self, "_trust_wait", None):
            self._lsp_trust_wait = root
            self.loop.post(lambda: self.askTrust.emit({"folder": str(root), "languageServers": True})
                              if self._lsp_trust_wait == root else None)
        return False

    def _client_for(self, d, start: bool = True):
        lang = d.lang
        if self._demo:
            return None
        root = self._lsp_root(d)
        key = (root, lang)
        if key in self._servers:
            c = self._servers[key]
            return c if c and c.alive else None
        if not start:
            return None
        info = LANGS.get(lang)
        if not info or not info[5]:
            return None
        argv = next(([self.which(a[0])] + a[1:] for a in info[5] if self.which(a[0])), None)
        if not argv:
            self._servers[key] = None
            self._server_note[lang] = ""
            return None
        if not self._lsp_allowed(root):
            return None
        quiet = False
        if lang == "GDScript":
            # Godot's editor is the helper: the one open on this project, if it is (it answers on a port), or else
            # Godot started by Forge without a window, just to answer (a Godot 4 project, and a Godot here to run it:
            # Godot Manager's, as the project wants). Looked for again on each file opened, never remembered as missing.
            import huginn_lsp_tcp
            major = hb.godot_major(root)
            if major == 3:
                argv = argv[:-1] + ["6008"]                            # (where Godot 3's editor listens; Godot 4's is 6005)
            # What listens on the editor's port is spoken to only if it's yours (/proc says who owns the socket): any
            # other user's program could take the port first, to be sent your code and to answer with changes.
            # Not yours: Godot is started on a port of its own instead, as when no editor is open.
            editor = huginn_lsp_tcp.port_open(argv[-2], int(argv[-1]))
            foreign = editor and not huginn_lsp_tcp.listener_mine(int(argv[-1]))
            if foreign and argv[-1] not in getattr(self, "_foreign_said", set()):     # (said once a session, not on every file)
                self._foreign_said = getattr(self, "_foreign_said", set()) | {argv[-1]}
                self.said.emit(f"Something that isn't yours is listening on Godot's port ({argv[-1]}), so Forge won't send it your code.", True)
            if not editor or foreign:
                godot = hb.godot_command(root) if (root / "project.godot").is_file() and major == 4 else ""
                if foreign and not godot:
                    self._server_note[lang] = f"another user's program is on Godot's port {argv[-1]}, so it isn't trusted: no suggestions"
                    return None
                if godot and str(root) in getattr(self, "_quiet_failed", set()):    # (it didn't start once: not tried on every file)
                    self._server_note[lang] = "Godot didn't start in the background: open the project in Godot for suggestions"
                    return None
                # Godot on a project runs the project's own code (editor plugins, @tool scripts, native extensions):
                # only once you've said this project may. Asked once; said no, not asked again this session.
                if godot and not self._godot_ok(lambda: [self._lsp_open(x) for x in list(self._docs) if x.lang == lang and self._lsp_root(x) == root], root):
                    self._server_note[lang] = "code help needs Godot, which runs this project's own code: open the project in Godot, or allow it"
                    return None
                if not godot:
                    self._server_note[lang] = ("open the project in Godot for suggestions" if major == 3 or not self._root
                                               else "get Godot (Godot Manager) for suggestions")
                    return None
                port = huginn_lsp_tcp.free_port()
                if not port:
                    self._server_note[lang] = "no free port for Godot's helper: open the project in Godot for suggestions"
                    return None
                argv = argv[:2] + ["--start", str(port), "--"] + shlex.split(godot) + ["--headless", "--editor", "--path", str(root), "--lsp-port", str(port)]
                quiet = True
        client = self.language_client(argv, root, info[4])
        if lang == "GDScript":
            client.proc.finished.connect(lambda *_, c=client, q=quiet: self._gdscript_gone(c, q))
        else:
            client.stopped.connect(lambda l=lang, c=client: self._helper_stopped(l, c))
        client.diagnostics.connect(self._got_diagnostics)
        client.on_edit = self._workspace_edit
        client.failed.connect(lambda why, l=lang: (self._server_note.__setitem__(l, ""), self.said.emit(f"{l} helper: {why}", True)) if l != "GDScript" else None)
        client.ready.connect(lambda l=lang, name="Godot (in the background)" if quiet else "Godot" if lang == "GDScript" else os.path.basename(argv[0]):
                             (self._server_note.__setitem__(l, name), self._changed()))
        self._servers[key] = client
        self._server_note[lang] = "starting Godot in the background (the first time, it imports the project)" if quiet else "starting " + os.path.basename(argv[0])
        return client

    def _godot_ok(self, retry, root: Path) -> bool:
        """Godot may run on this project (it was allowed: here, for its tasks, or it's one Forge made)."""
        if self._demo:
            return True
        text = hb.godot_trust_text(root)
        if self._cmd_key(text, root) in self._state.get("allowed", []):
            return True
        if str(root) in getattr(self, "_godot_no", set()) or getattr(self, "_trust_wait", None):
            return False                                            # (said no this session, or a question is already up)
        return self._trusted(hb.GODOT_TRUST_WHAT, text, retry, root)

    def _gdscript_gone(self, client, quiet: bool) -> None:
        """GDScript's helper went: the editor was closed (looked for again on the next file), or the Godot Forge
        started never answered (not started again this session; the editor still is, when it's opened)."""
        key = (client.root, "GDScript")
        if self._servers.get(key) is not client:
            return  # A new project can already have a replacement while the old bridge closes.
        self._servers.pop(key, None)
        note = ""
        if quiet and not getattr(client, "answered", False) and not getattr(client, "_planned", False):
            self._quiet_failed = getattr(self, "_quiet_failed", set()) | {str(client.root)}
            note = "Godot didn't start in the background: open the project in Godot for suggestions"
        self._server_note["GDScript"] = note
        self._changed()

    def _helper_stopped(self, lang: str, client) -> None:
        """A language helper ended on its own: started again (a few times a session), and told about every open file
        in its language; past that, say so rather than go quiet."""
        key = (client.root, lang)
        if self._servers.get(key) is not client:
            return
        self._servers.pop(key, None)
        self._restarts = getattr(self, "_restarts", {})
        self._restarts[key] = self._restarts.get(key, 0) + 1
        if self._restarts[key] > LSP_RESTARTS:
            self._servers[key] = None
            self._server_note[lang] = "stopped"
            self.said.emit(f"The {lang} helper keeps stopping, so suggestions and checks for {lang} are off until Forge starts again.", True)
            self._changed()
            return
        self.said.emit(f"The {lang} helper stopped; it's starting again.", True)
        for d in [d for d in self._docs if d.lang == lang and self._lsp_root(d) == client.root]:
            self._lsp_open(d)
        self._changed()

    def _lsp_open(self, d) -> None:
        if d.binary:
            return
        c = self._client_for(d)
        if c:
            c.notify("textDocument/didOpen", {"textDocument": {"uri": d.uri, "languageId": LANGS[d.lang][4], "version": d.version, "text": d.text}})

    def _lsp_close(self, d) -> None:
        c = self._client_for(d, start=False)
        if c:
            c.notify("textDocument/didClose", {"textDocument": {"uri": d.uri}})

    def _push_changes(self) -> None:
        for i in sorted(getattr(self, "_pending", set())):
            if 0 <= i < len(self._docs):
                d = self._docs[i]
                c = self._client_for(d, start=False)
                if c:
                    c.notify("textDocument/didChange", {"textDocument": {"uri": d.uri, "version": d.version}, "contentChanges": [{"text": d.text}]})
                else:
                    self._lint_python(d)
        self._pending = set()

    def _lint_python(self, d) -> None:
        """Without a language server, Python still gets its syntax checked as you type; JSON its validity."""
        if self._client_for(d, start=False):
            return
        before = d.problems
        if d.lang == "Python" and len(d.text) > 200_000:      # a big file: checked by another Python, so this window never waits
            self._lint_far(d)
            return
        if d.lang == "Python":
            try:
                compile(d.text, d.path, "exec", dont_inherit=True)
                d.problems = []
            except SyntaxError as e:
                d.problems = [{"line": max(0, (e.lineno or 1) - 1), "col": max(0, (e.offset or 1) - 1), "endLine": max(0, (e.lineno or 1) - 1), "endCol": max(0, (e.offset or 1)),
                               "severity": 1, "message": e.msg, "source": "python"}]
            except (ValueError, RecursionError):
                pass
        elif d.lang == "JSON" and d.path.endswith(".json"):
            try:
                json.loads(d.text or "null")
                d.problems = []
            except ValueError as e:
                d.problems = [{"line": getattr(e, "lineno", 1) - 1, "col": getattr(e, "colno", 1) - 1, "endLine": getattr(e, "lineno", 1) - 1, "endCol": getattr(e, "colno", 1),
                               "severity": 1, "message": getattr(e, "msg", str(e)), "source": "json"}]
        if d.problems != before:
            self._changed()

    def _lint_far(self, d) -> None:
        """Python's syntax check of a big file (a second, at 100,000 lines), in its own process: the answer comes back
        when it's ready, and is kept only if nothing was typed meanwhile."""
        old = getattr(d, "lint_proc", None)
        if old is not None and old.returncode is None:
            old.kill()
        p, version = Process(self.loop, lines=False), d.version
        d.lint_proc = p
        output = bytearray()
        p.stdout_bytes.connect(output.extend)
        self._checks.add(p)
        p.finished.connect(lambda code: self._lint_far_done(d, p, version, output))
        try:
            p.start([sys.executable, "-I", "-c", self.LINT_FAR, d.path])
        except OSError:
            self._checks.discard(p)
            d.lint_proc = None
            return
        p.write(d.text.encode("utf-8", "surrogatepass"))
        p.close_stdin()

    def _lint_far_done(self, d, p, version: int, output) -> None:
        self._checks.discard(p)
        if getattr(d, "lint_proc", None) is not p:
            return
        d.lint_proc = None
        if d.version != version or d not in self._docs or self._client_for(d, start=False):
            return
        try:
            got = json.loads(output.decode() or "null")
        except ValueError:
            return
        if got is None:
            return
        before = d.problems
        d.problems = [{"line": max(0, got[0] - 1), "col": max(0, got[1] - 1), "endLine": max(0, got[0] - 1), "endCol": max(0, got[1]),
                       "severity": 1, "message": got[2], "source": "python"}] if got else []
        if d.problems != before:
            self._changed()

    def _got_diagnostics(self, uri: str, items: list) -> None:
        for d in self._docs:
            if d.uri == uri:
                d.problems = items
                self._changed()
                return

    def complete(self, i: int, line: int, col: int) -> None:
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c:
            self.completions.emit(i, self._with_snippets(d, line, col, self._word_completions(d, line, col)))
            return
        self._push_changes()

        def got(result, error):
            items = result.get("items", []) if isinstance(result, dict) else (result or [])
            out, raw = [], {}
            for n, it in enumerate(items[:200]):
                if not isinstance(it, dict):
                    continue
                edit = it.get("textEdit") or {}
                text = edit.get("newText") or it.get("insertText") or it.get("label", "")
                item = {"label": it.get("label", ""), "insert": text, "detail": (it.get("detail") or "")[:80], "kind": it.get("kind", 1),
                        "sort": it.get("sortText") or it.get("label", ""), "key": str(n), "doc": doc_text(it.get("documentation")),
                        "more": bool(it.get("additionalTextEdits"))}         # (more: it adds something elsewhere too, an import)
                if it.get("insertTextFormat") == 2 and re.search(r"\$\{?\d", text):
                    item["snippet"] = text
                raw[str(n)] = it
                out.append(item)
            above = "\n".join(d.text.split("\n")[:line])           # (what an import would go into: unchanged when it's put in)
            self._comp_raw = {"tab": i, "uri": d.uri, "line": line, "items": raw, "above": hashlib.sha256(above.encode("utf-8", "surrogatepass")).hexdigest()}
            out.sort(key=lambda x: x["sort"])
            for n, item in enumerate(out):
                item["rank"] = n                                          # the server's own order, as a hint
            self.completions.emit(i, self._with_snippets(d, line, col, self._ranked(d, line, out) if out else self._word_completions(d, line, col)))
        c.request("textDocument/completion", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)
