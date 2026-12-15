"""Forge: the language server connection."""
import json
import os
import re
from pathlib import Path
from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .code_languages import LSP_MAX, LSP_WAIT_MS, SERVER_SETTINGS
from .code_styling import SEM_MODS, SEM_TYPES


# ============================================================================================ language servers
def doc_text(doc) -> str:
    """A helper's documentation (plain text or Markdown) as plain text for beside a suggestion: code fences dropped,
    blank lines kept to one, at most 1,500 characters."""
    text = doc.get("value", "") if isinstance(doc, dict) else doc if isinstance(doc, str) else ""
    text = re.sub(r"^```[^\n]*\n?", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:1500] + ("…" if len(text) > 1500 else "")


class LspClient(QObject):
    """One language server for one project: speaks JSON-RPC over the server's standard input and output."""
    diagnostics = Signal(str, list)          # file uri, [{line, col, endLine, endCol, severity, message, source}]
    applyEdit = Signal(dict)                 # a WorkspaceEdit the server wants made (after a command)
    ready = Signal()
    failed = Signal(str)

    def __init__(self, argv: list, root: Path, lang_id: str, parent=None):
        super().__init__(parent)
        self.argv, self.root, self.lang_id = argv, root, lang_id
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(root))
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.errorOccurred.connect(lambda e: self.failed.emit(f"{argv[0]} didn't start") if e == QProcess.FailedToStart else None)
        self.proc.finished.connect(lambda *_: self._gone())
        self._buf, self._next, self._waiting, self._queue = b"", 1, {}, []
        self.up, self.caps, self.alive = False, {}, True
        self.on_edit = None                                   # makes a server's workspace/applyEdit (True: all of it was made); none: refused
        self.proc.start(argv[0], argv[1:])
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

    stopped = Signal()                       # the helper ended (crashed, or was stopped)

    def _gone(self) -> None:
        self.alive, self.up = False, False
        waiting, self._waiting = self._waiting, {}
        for then in waiting.values():                     # every question still open gets an answer: none
            try:
                then(None, {"message": "the helper stopped"})
            except Exception:                             # noqa: BLE001 (one caller's trouble doesn't keep the rest waiting)
                pass
        if not getattr(self, "_planned", False):
            try:
                self.stopped.emit()
            except RuntimeError:                          # (Forge itself going away: nobody to tell)
                pass

    def _expire(self, rid: int) -> None:
        then = self._waiting.pop(rid, None)
        if then:
            try:
                then(None, {"message": "the helper didn't answer in time"})
            except Exception:                             # noqa: BLE001
                pass

    def _started(self, result, error) -> None:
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
        if self.up or early:
            self._send(msg)
        else:
            self._queue.append(msg)

    def _request(self, method: str, params: dict, then=None, early: bool = False) -> int:
        rid = self._next
        self._next += 1
        if then:
            self._waiting[rid] = then
            if not early:                                 # (a helper that never answers doesn't keep Forge waiting for ever)
                QTimer.singleShot(LSP_WAIT_MS, self, lambda r=rid: self._expire(r))
        self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}, early)
        return rid

    def notify(self, method: str, params: dict) -> None:
        self._post({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict, then) -> int:
        return self._request(method, params, then)

    def _read(self) -> None:
        self._buf += bytes(self.proc.readAllStandardOutput())
        while True:
            head_end = self._buf.find(b"\r\n\r\n")
            if head_end < 0:
                return
            m = re.search(rb"Content-Length:\s*(\d+)", self._buf[:head_end], re.I)
            if not m:
                self._buf = self._buf[head_end + 4:]
                continue
            size = int(m.group(1))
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

    def stop(self) -> None:
        self._planned = True                              # (stopped on purpose: not a crash to start again from)
        if self.alive and self.proc.state() != QProcess.NotRunning:
            if self.up:
                self._send({"jsonrpc": "2.0", "id": self._next, "method": "shutdown", "params": None})
                self._send({"jsonrpc": "2.0", "method": "exit", "params": None})
                self.proc.waitForFinished(800)
            if self.proc.state() != QProcess.NotRunning:
                self.proc.kill()
                self.proc.waitForFinished(500)
