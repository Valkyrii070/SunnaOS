"""One language server per project and language, using JSON-RPC over pipes."""
import json
import os
import re
from pathlib import Path

from .loop import Event, Loop
from .process import Process

SERVER_SETTINGS = {"pylsp": {"plugins": {"pycodestyle": {"enabled": False}, "mccabe": {"enabled": False}, "pyflakes": {"enabled": True}}}}
LSP_MAX = 64 * 1024 * 1024                                # the most one language-server message may be
LSP_WAIT_MS = 30_000                                      # how long one question to a helper may go unanswered
SEM_TYPES = ["namespace", "type", "class", "enum", "interface", "struct", "typeParameter", "parameter", "variable", "property", "enumMember", "event",
             "function", "method", "macro", "keyword", "modifier", "comment", "string", "number", "regexp", "operator", "decorator", "label"]
SEM_MODS = ["declaration", "definition", "readonly", "static", "deprecated", "abstract", "async", "modification", "documentation", "defaultLibrary"]
HEADER_MAX = 8192
SHUTDOWN_MS = 800


class LspSession:
    """Protocol shared by the core client and the Qt signal adapter."""

    def _start(self, loop: Loop, process: Process, argv: list, root: Path, lang_id: str):
        self.loop, self.proc = loop, process
        self.argv, self.root, self.lang_id = argv, root, lang_id
        self._buf, self._next, self._waiting, self._queue = bytearray(), 1, {}, []
        self._timeouts = {}
        self._shutdown = None
        self._planned = False
        self.up, self.caps, self.alive = False, {}, True
        self.on_edit = None
        self.proc.stdout_bytes.connect(self._feed)
        self.proc.finished.connect(self._gone)
        try:
            self.proc.start(argv, cwd=root)
        except OSError:
            # Give the caller time to connect its listeners, as with an asynchronous launch.
            self.alive = False
            loop.post(self._failed_start)
            return
        self._request("initialize", {
            "processId": os.getpid(), "rootUri": root.as_uri(), "rootPath": str(root), "clientInfo": {"name": "Sunna Code"},
            "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
            "capabilities": {"textDocument": {
                "synchronization": {"didSave": True, "dynamicRegistration": False},
                "completion": {"completionItem": {"snippetSupport": True, "documentationFormat": ["plaintext", "markdown"],
                                                  "resolveSupport": {"properties": ["documentation", "detail", "additionalTextEdits"]}}, "contextSupport": True},
                "signatureHelp": {"signatureInformation": {"documentationFormat": ["plaintext", "markdown"], "parameterInformation": {"labelOffsetSupport": True},
                                                           "activeParameterSupport": True}},
                "codeAction": {"codeActionLiteralSupport": {"codeActionKind": {"valueSet": ["", "quickfix", "refactor", "source", "source.organizeImports"]}}},
                "hover": {"contentFormat": ["plaintext", "markdown"]}, "definition": {"linkSupport": True}, "references": {}, "implementation": {"linkSupport": True}, "typeDefinition": {"linkSupport": True},
                "declaration": {"linkSupport": True}, "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                "documentHighlight": {},
                "rename": {"prepareSupport": False},
                "publishDiagnostics": {"relatedInformation": False}, "formatting": {}, "inlayHint": {},
                "selectionRange": {}, "callHierarchy": {}, "typeHierarchy": {}, "codeLens": {},
                "semanticTokens": {"requests": {"full": True, "range": False}, "tokenTypes": SEM_TYPES, "tokenModifiers": SEM_MODS, "formats": ["relative"],
                                   "multilineTokenSupport": False, "overlappingTokenSupport": False, "augmentsSyntaxTokens": True}},
                "workspace": {"workspaceFolders": True, "configuration": True, "workspaceEdit": {"documentChanges": True}, "applyEdit": True, "executeCommand": {}}}},
            self._started, early=True)

    def _failed_start(self):
        if not self._planned:
            self.failed.emit(f"{self.argv[0]} didn't start")
        self._gone()

    def _cancel_pending(self):
        for timer in getattr(self, "_timeouts", {}).values():
            timer.cancel()
        self._timeouts = {}
        self._queue = []
        self._buf = bytearray()
        waiting, self._waiting = self._waiting, {}
        for then in waiting.values():                     # every question still open gets an answer: none
            try:
                then(None, {"message": "the helper stopped"})
            except Exception:                             # noqa: BLE001 (one caller's trouble doesn't keep the rest waiting)
                pass

    def _gone(self, code=None) -> None:
        if getattr(self, "_shutdown", None):
            self._shutdown.cancel()
        self.alive, self.up = False, False
        self._cancel_pending()
        if not getattr(self, "_planned", False):
            try:
                self.stopped.emit()
            except RuntimeError:                          # (Forge itself going away: nobody to tell)
                pass

    def _expire(self, rid: int) -> None:
        self._timeouts.pop(rid, None)
        then = self._waiting.pop(rid, None)
        if then:
            try:
                then(None, {"message": "the helper didn't answer in time"})
            except Exception:                             # noqa: BLE001
                pass

    def _started(self, result, error) -> None:
        if self._planned:
            return
        if error:
            self.failed.emit(str(error.get("message", error)))
            return
        self.caps = (result or {}).get("capabilities", {})
        self.answered = True                              # (it did start: up again goes false when it stops)
        self._send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        self._send({"jsonrpc": "2.0", "method": "workspace/didChangeConfiguration", "params": {"settings": SERVER_SETTINGS}})
        self.up = True
        for msg in self._queue:
            self._send(msg)
        self._queue = []
        self.ready.emit()

    def _send(self, msg: dict) -> None:
        body = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)

    def _post(self, msg: dict, early: bool = False) -> None:
        if not self.alive or self._planned:
            return
        if self.up or early:
            self._send(msg)
        else:
            self._queue.append(msg)

    def _request(self, method: str, params: dict, then=None, early: bool = False) -> int:
        rid = self._next
        self._next += 1
        if not self.alive or self._planned:
            if then:
                then(None, {"message": "the helper stopped"})
            return rid
        if then:
            self._waiting[rid] = then
            if not early:                                 # (a helper that never answers doesn't keep Forge waiting for ever)
                self._timeouts[rid] = self.loop.later(LSP_WAIT_MS, lambda: self._expire(rid))
        self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}, early)
        return rid

    def notify(self, method: str, params: dict) -> None:
        self._post({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict, then) -> int:
        return self._request(method, params, then)

    def _feed(self, data: bytes) -> None:
        if getattr(self, "_planned", False):
            return
        self._buf += data
        while True:
            head_end = self._buf.find(b"\r\n\r\n")
            if head_end > HEADER_MAX or (head_end < 0 and len(self._buf) > HEADER_MAX):
                self._buf = bytearray()
                self.proc.kill()
                return
            if head_end < 0:
                return
            m = re.search(rb"Content-Length:\s*(\d+)", self._buf[:head_end], re.I)
            if not m:
                self._buf = self._buf[head_end + 4:]
                continue
            digits = m.group(1).lstrip(b"0") or b"0"
            size = int(digits) if len(digits) <= len(str(LSP_MAX)) else LSP_MAX + 1
            if size > LSP_MAX:                                 # a helper sending more than any answer needs: it's stopped
                self._buf = b""
                self.proc.kill()
                return
            if len(self._buf) < head_end + 4 + size:
                return
            body, self._buf = self._buf[head_end + 4:head_end + 4 + size], self._buf[head_end + 4 + size:]
            try:
                msg = json.loads(body)
                if isinstance(msg, dict):
                    self._handle(msg)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                continue                                      # (one message the helper got wrong: the next is read)

    def _handle(self, msg: dict) -> None:
        if "id" in msg and ("result" in msg or "error" in msg) and "method" not in msg:
            timer = getattr(self, "_timeouts", {}).pop(msg["id"], None)
            if timer:
                timer.cancel()
            then = self._waiting.pop(msg["id"], None)
            if then:
                then(msg.get("result"), msg.get("error"))
            return
        method = msg.get("method", "")
        if method == "textDocument/publishDiagnostics":
            p = msg.get("params", {})
            out = []
            for d in p.get("diagnostics", []) if isinstance(p, dict) and isinstance(p.get("diagnostics"), list) else []:
                if not isinstance(d, dict) or not isinstance(d.get("range", {}), dict):
                    continue
                r = d.get("range", {})
                out.append({"line": r.get("start", {}).get("line", 0), "col": r.get("start", {}).get("character", 0),
                            "endLine": r.get("end", {}).get("line", 0), "endCol": r.get("end", {}).get("character", 0),
                            "severity": d.get("severity", 1), "message": d.get("message", ""), "source": d.get("source", "")})
            self.diagnostics.emit(p.get("uri", ""), out)
        elif "id" in msg:                                     # a request from the server: answer politely
            result = None
            if method == "workspace/configuration":
                result = [SERVER_SETTINGS.get((it.get("section") or "").split(".")[0]) for it in msg.get("params", {}).get("items", [])]
            elif method == "workspace/workspaceFolders":
                result = [{"uri": self.root.as_uri(), "name": self.root.name}]
            elif method == "workspace/applyEdit":
                # Made only by Code's own check (inside the project, nothing changed on disk meanwhile, nothing written
                # without asking), and answered truthfully: anything less than all of it is "not applied".
                p = msg.get("params")
                edit = p.get("edit") if isinstance(p, dict) else None
                applied = False
                if isinstance(edit, dict) and self.on_edit is not None:
                    try:
                        applied = bool(self.on_edit(edit))
                    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError):
                        applied = False
                result = {"applied": True} if applied else {"applied": False, "failureReason": "Sunna Code didn't make this change: it reaches outside "
                                                            "the project, a file changed on disk, or it couldn't be made safely."}
            self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    def stop(self):
        """A stuck helper must not stall a project switch or restart after a planned stop."""
        if self._planned:
            return
        self._planned = True
        if not self.alive:
            return
        # A new project may open before this process exits. Resolve outstanding
        # requests while their callbacks still refer to the old project.
        self._cancel_pending()
        if self.up:
            self._send({"jsonrpc": "2.0", "id": self._next, "method": "shutdown", "params": None})
            self._send({"jsonrpc": "2.0", "method": "exit", "params": None})
            self.proc.close_stdin()
            self._shutdown = self.loop.later(SHUTDOWN_MS, lambda: self.proc.kill(group=True))
        else:
            self.proc.kill(group=True)


class LspClient(LspSession):
    def __init__(self, loop: Loop, argv: list, root: Path, lang_id: str):
        self.diagnostics = Event()
        self.applyEdit = Event()
        self.ready = Event()
        self.failed = Event()
        self.stopped = Event()
        self._start(loop, Process(loop, lines=False), argv, root, lang_id)
