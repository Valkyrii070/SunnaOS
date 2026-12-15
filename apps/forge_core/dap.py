"""Debug Adapter Protocol sessions over a private helper's standard streams."""
import json
import re
from pathlib import Path

from .loop import Event, Loop
from .process import Process

HEADER_LIMIT = 8192
MESSAGE_LIMIT = 64 * 1024 * 1024
DISCONNECT_SECONDS = 1.0
FLUSH_SECONDS = 0.3


class DapSession:
    """Transport shared by headless clients and the Qt signal adapter."""

    def _start(self, loop: Loop, argv: list, cwd: str):
        self._buf = bytearray()
        self._seq = 1
        self._waiting = {}
        self._closing = False
        self._closed = False
        self.proc = Process(loop, lines=False)
        self.proc.stdout_bytes.connect(self._feed)
        self.proc.finished.connect(self._went)
        try:
            self.proc.start(argv, cwd=cwd)
        except OSError:
            # The debugger connects gone immediately after construction.
            loop.post(self._went)

    def request(self, command: str, args: dict = None, then=None) -> int:
        seq = self._seq
        self._seq += 1
        msg = {"seq": seq, "type": "request", "command": command}
        if args is not None:
            msg["arguments"] = args
        if then:
            self._waiting[seq] = then
        body = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        return seq

    def _feed(self, data: bytes):
        self._buf.extend(data)
        while not self._closed:
            end = self._buf.find(b"\r\n\r\n")
            if end < 0 and len(self._buf) <= HEADER_LIMIT:
                return
            if not 0 <= end <= HEADER_LIMIT:
                self.proc.kill()
                return
            match = re.search(rb"^Content-Length:[ \t]*([0-9]{1,9})[ \t]*\r?$", self._buf[:end], re.I | re.M)
            if not match or int(match[1]) > MESSAGE_LIMIT:
                self.proc.kill()
                return
            start = end + 4
            stop = start + int(match[1])
            if len(self._buf) < stop:
                return
            body = self._buf[start:stop]
            del self._buf[:stop]
            try:
                msg = json.loads(body)
            except (ValueError, RecursionError):
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "response" and isinstance(msg.get("request_seq"), int):
                then = self._waiting.pop(msg["request_seq"], None)
                if then:
                    then(msg.get("body") or {}, None if msg.get("success") else (msg.get("message") or "failed"))
            elif self._closing:
                continue  # Late events from the old game must not reach another session.
            elif msg.get("type") == "event":
                payload = msg.get("body") or {}
                if isinstance(msg.get("event"), str) and isinstance(payload, dict):
                    self.event.emit(msg["event"], payload)
            elif msg.get("type") == "request" and msg.get("command") == "runInTerminal":
                self._reply(msg, {})  # We always ask for the internal console.

    def _reply(self, req: dict, body: dict) -> None:
        msg = {"seq": self._seq, "type": "response", "request_seq": req.get("seq"), "success": True, "command": req.get("command"), "body": body}
        self._seq += 1
        data = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)

    def _went(self, code=None):
        if not self._closed and not self._closing:
            self._closed = True
            self._waiting.clear()
            self.gone.emit()

    def disconnect_adapter(self, terminate: bool, *, godot: bool) -> bool:
        # Flushing the pipe only reaches our bridge. Killing it before Godot replies
        # can strand a paused game. During this wait dispatch only the disconnect reply.
        self._closing = True
        self._waiting.clear()
        replies = []
        self.request("disconnect", {"terminateDebuggee": terminate}, lambda body, error: replies.append(error))
        if godot:
            self.proc.drain_until(lambda: bool(replies), DISCONNECT_SECONDS)
            return replies == [None]
        self.proc.drain_until(lambda: not self.proc.pending_input, FLUSH_SECONDS)
        return not self.proc.pending_input

    def stop(self):
        self._closed = True
        self._waiting.clear()
        self.proc.dispose()


class DapClient(DapSession):
    def __init__(self, loop: Loop, argv: list, cwd: str):
        self.event = Event()
        self.gone = Event()
        self._start(loop, argv, cwd)


OBJECT = re.compile(r"<(?:[\w.]+\.)?(\w+) (?:object|instance) at 0x[0-9a-fA-F]+>")


def shown(value: str) -> str:
    """A value as the lists show it: Python's <game.Enemy object at 0x7f…> as Enemy (its contents open below)."""
    if re.fullmatch(r"<EncodedObjectAsID#-?\d+>", value or ""):
        return "Object"
    m = OBJECT.fullmatch(value or "")
    return m.group(1) if m else value


GODOT_LAUNCH_GRACE_MS = 3000    # Allow a delayed process announcement after an ambiguous exit.


GODOT_ATTACH_HELP = ("Start the game from Godot’s editor. For a game started by hand, turn on Debug › Keep Debug Server Open, "
                     "restart the editor, then start the game with --remote-debug tcp://127.0.0.1:6007.")


def ptrace_note() -> str:
    """Why attaching to a running program may be refused on this system ("" when nothing stands in the way)."""
    try:
        scope = int(Path("/proc/sys/kernel/yama/ptrace_scope").read_text().strip())
    except (OSError, ValueError):
        return ""
    if scope >= 2:
        return "This system lets only an administrator attach to running programs (kernel.yama.ptrace_scope is 2 or more)."
    if scope == 1:
        return ("This system only lets a program be attached to by the one that started it (kernel.yama.ptrace_scope is 1, Ubuntu's default). "
                "To allow it until the next restart, run in a terminal:  sudo sysctl kernel.yama.ptrace_scope=0")
    return ""


def s_is_big(name: str) -> bool:
    """Globals and the like are opened only when asked: there's a lot in them."""
    return name.lower() in ("globals", "global", "registers", "module")


class _LaunchTimer:
    """One replaceable deadline for the launch that has not announced its game yet."""

    def __init__(self, loop, callback):
        self.loop = loop
        self.callback = callback
        self.handle = None

    def start(self, ms):
        self.stop()
        self.handle = self.loop.later(ms, self._fire)

    def _fire(self):
        self.handle = None
        self.callback()

    def stop(self):
        if self.handle is not None:
            self.handle.cancel()
            self.handle = None

    def isActive(self):
        return self.handle is not None

    def setInterval(self, ms):
        if self.isActive():
            self.start(ms)


class DebuggerModel:
    """The debug session, breakpoints, watches and call stack shared by frontends."""

    def _make_client(self, argv, cwd):
        return DapClient(self.loop, argv, cwd)

    def _make_process(self):
        return Process(self.loop)

    def _setup(self, loop: Loop):
        self.loop = loop
        self._client = None
        self._awaiting_game = self._early_exit = False
        self._launch_timer = _LaunchTimer(loop, self._game_missing)
        self._state, self._adapter, self._reason = "idle", "", ""
        self._there, self._here = (lambda p: p), (lambda p: p)
        self._frames, self._frame, self._thread = [], -1, 0
        self._rows, self._open = [], set()
        self._console = []
        self._breakpoints = {}                # path -> {0-based line: {"condition", "hit", "log", "on"}}
        self._verified = {}                   # path -> {line: verified}
        self._bp_ids = {}                     # the adapter's id for a breakpoint -> (path, line)
        self._functions = []                  # breakpoints on a function by name: [{"name", "condition", "on"}]
        self._exc_choice = {}                 # exception filter id -> on (the person's choices, kept with the project)
        self._exc_filters = []                # what this debugger offers: [{"filter", "label", "on", "about"}]
        self._watch, self._watch_rows = [], []
        self._threads, self._exception, self._temp = [], "", None
        self._caps, self._told = {}, set()
        self._hover = ("", "")
        self._building, self._keep_console = None, False
        self._where = ("", -1)
        self._launch = None
        self._configured = False

    # -------------------------------------------------------------- what the window shows
    @property
    def state(self):
        return self._state

    @property
    def active(self):
        return self._state != "idle"

    @property
    def attached(self):
        return self._state != "idle" and getattr(self, "_request", "launch") == "attach"

    @property
    def adapter(self):
        return self._adapter

    @property
    def reason(self):
        return self._reason

    @property
    def frames(self):
        return self._frames

    @property
    def frame(self):
        return self._frame

    @property
    def variables(self):
        return self._rows

    @property
    def console(self):
        return self._console[-600:]

    @property
    def output(self):
        return self._console[-600:]

    @property
    def whereFile(self):
        return self._where[0]

    @property
    def whereLine(self):
        return self._where[1]

    @property
    def threads(self):
        return self._threads if len(self._threads) > 1 else []

    @property
    def thread(self):
        return self._thread

    @property
    def exception(self):
        return self._exception

    @property
    def watches(self):
        return self._watch_rows

    @property
    def exceptionFilters(self):
        return self._exc_filters

    @property
    def functionBreakpoints(self):
        return [dict(f, index=i) for i, f in enumerate(self._functions)]

    @property
    def canSetValue(self):
        return bool(self._caps.get("supportsSetVariable"))

    @property
    def hoverExpression(self):
        return self._hover[0]

    @property
    def hoverValue(self):
        return self._hover[1]

    # -------------------------------------------------------------- breakpoints
    @staticmethod
    def _entry(raw) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        return {"condition": str(raw.get("condition") or "")[:500], "hit": str(raw.get("hit") or "")[:60], "log": str(raw.get("log") or "")[:500],
                "on": raw.get("on", True) is not False}

    def lines_for(self, path: str) -> list:
        return sorted(self._breakpoints.get(path, {}))

    def marks_for(self, path: str) -> list:
        """The breakpoints of a file as the gutter draws them: [{line, kind ("stop", "condition", "log", "off"),
        verified (False when the running debugger couldn't place it), condition, hit, log}]."""
        seen = self._verified.get(path, {}) if self._client is not None and self._configured else {}
        out = []
        for line, b in sorted(self._breakpoints.get(path, {}).items()):
            kind = "off" if not b["on"] else "log" if b["log"] else "condition" if b["condition"] or b["hit"] else "stop"
            out.append({"line": line, "kind": kind, "verified": seen.get(line, True) if b["on"] else True, "condition": b["condition"], "hit": b["hit"], "log": b["log"]})
        return out

    def all_breakpoints(self) -> dict:
        """For keeping with the project: a plain breakpoint as its line, one with more to it as a map."""
        out = {}
        for path, lines in self._breakpoints.items():
            if lines:
                out[path] = [line if b == self._entry({}) else dict(b, line=line) for line, b in sorted(lines.items())]
        return out

    def set_all(self, saved: dict) -> None:
        self._breakpoints = {}
        for path, rows in (saved or {}).items():
            got = {}
            for row in rows if isinstance(rows, list) else []:
                try:
                    if isinstance(row, dict):
                        got[int(row["line"])] = self._entry(row)
                    else:
                        got[int(row)] = self._entry({})
                except (KeyError, TypeError, ValueError):
                    continue
            if got:
                self._breakpoints[str(path)] = got

    def saved(self) -> dict:
        """The rest of the debugger's set-up kept with the project: watched expressions, exception choices, function
        breakpoints."""
        return {"watch": list(self._watch), "exceptions": dict(self._exc_choice), "functions": [dict(f) for f in self._functions]}

    def restore(self, saved: dict) -> None:
        saved = saved if isinstance(saved, dict) else {}
        self._watch = [str(w)[:300] for w in saved.get("watch", []) if isinstance(w, str) and w.strip()][:100]
        self._exc_choice = {str(k): bool(v) for k, v in (saved.get("exceptions") or {}).items()} if isinstance(saved.get("exceptions"), dict) else {}
        self._functions = [{"name": str(f.get("name", ""))[:200], "condition": str(f.get("condition") or "")[:500], "on": f.get("on", True) is not False}
                           for f in saved.get("functions", []) if isinstance(f, dict) and str(f.get("name", "")).strip()][:100]
        self._watch_rows = [{"expr": w, "value": "", "error": "", "ref": 0, "depth": 0, "open": False, "watch": i} for i, w in enumerate(self._watch)]
        self.changed.emit()

    def _changed_breakpoints(self, path: str) -> None:
        if self._client and self._configured:
            self._send_breakpoints(path)
        self.changed.emit()

    def toggle(self, path: str, line: int) -> list:
        lines = self._breakpoints.setdefault(path, {})
        if line in lines:
            del lines[line]
        else:
            lines[line] = self._entry({})
        self._changed_breakpoints(path)
        return self.lines_for(path)

    def edit(self, path: str, line: int, condition: str = "", hit: str = "", log: str = "") -> None:
        """A breakpoint's condition (stops only when it's true), hit count (stops on that hit: 5, >= 5, % 5) or
        message (a logpoint: prints the message, {expressions} worked out, and carries on). Made if not there."""
        self._breakpoints.setdefault(path, {})[line] = self._entry({"condition": condition.strip(), "hit": hit.strip(), "log": log.strip(), "on": True})
        self._changed_breakpoints(path)

    def enable(self, path: str, line: int, on: bool) -> None:
        b = self._breakpoints.get(path, {}).get(line)
        if b is not None and b["on"] != bool(on):
            b["on"] = bool(on)
            self._changed_breakpoints(path)

    def remove(self, path: str, line: int) -> None:
        if self._breakpoints.get(path, {}).pop(line, None) is not None:
            self._changed_breakpoints(path)

    def every(self) -> list:
        """Every breakpoint, for the Breakpoints list: [{path, line, kind, condition, hit, log, on}]."""
        out = []
        for path in sorted(self._breakpoints):
            for m in self.marks_for(path):
                out.append(dict(m, path=path, on=m["kind"] != "off"))
        return out

    def enableAll(self, on: bool) -> None:
        for path, lines in self._breakpoints.items():
            for b in lines.values():
                b["on"] = bool(on)
            if self._client and self._configured:
                self._send_breakpoints(path)
        for f in self._functions:
            f["on"] = bool(on)
        if self._client and self._configured:
            self._send_functions()
        self.changed.emit()

    def removeAll(self) -> None:
        paths = list(self._breakpoints)
        self._breakpoints, self._functions = {}, []
        if self._client and self._configured:
            for path in paths:
                self._send_breakpoints(path)
            self._send_functions()
        self.changed.emit()

    def shift(self, path: str, at_line: int, delta: int) -> None:
        """Lines were added or removed in a file: breakpoints below keep pointing at the same code."""
        if not delta or path not in self._breakpoints:
            return
        self._breakpoints[path] = {(l + delta if l > at_line else l): b for l, b in self._breakpoints[path].items()
                                   if not (delta < 0 and at_line < l <= at_line - delta)}

    # function breakpoints: stop when a function by that name is entered
    def addFunction(self, name: str) -> None:
        name = name.strip()
        if name and not any(f["name"] == name for f in self._functions):
            self._functions.append({"name": name[:200], "condition": "", "on": True})
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    def enableFunction(self, i: int, on: bool) -> None:
        if 0 <= i < len(self._functions):
            self._functions[i]["on"] = bool(on)
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    def removeFunction(self, i: int) -> None:
        if 0 <= i < len(self._functions):
            self._functions.pop(i)
            if self._client and self._configured:
                self._send_functions()
            self.changed.emit()

    # exceptions: which the program stops on (the debugger's own choices: raised, uncaught, C++'s throw and catch…)
    def chooseException(self, filter_id: str, on: bool) -> None:
        self._exc_choice[filter_id] = bool(on)
        for f in self._exc_filters:
            if f["filter"] == filter_id:
                f["on"] = bool(on)
        if self._client and self._configured:
            self._send_exceptions()
        self.changed.emit()

    # -------------------------------------------------------------- watched expressions
    def addWatch(self, expression: str) -> None:
        expression = expression.strip()
        if not expression or expression in self._watch:
            return
        self._watch.append(expression[:300])
        self._rebuild_watch()

    def editWatch(self, i: int, expression: str) -> None:
        if 0 <= i < len(self._watch):
            if expression.strip():
                self._watch[i] = expression.strip()[:300]
            else:
                self._watch.pop(i)
            self._rebuild_watch()

    def removeWatch(self, i: int) -> None:
        if 0 <= i < len(self._watch):
            self._watch.pop(i)
            self._rebuild_watch()

    def _rebuild_watch(self) -> None:
        self._watch_rows = [{"expr": w, "value": "", "error": "", "ref": 0, "depth": 0, "open": False, "watch": i} for i, w in enumerate(self._watch)]
        self._evaluate_watch()
        self.changed.emit()

    def _evaluate_watch(self) -> None:
        if self._client is None or self._state != "stopped":
            for row in self._watch_rows:
                row.update(value="", error="", ref=0)
            return
        for i, expr in enumerate(self._watch):
            def got(body, error, i=i, expr=expr):
                if self._client is None:
                    return
                row = next((r for r in self._watch_rows if r.get("watch") == i and r["expr"] == expr), None)
                if row is None:
                    return
                row.update(value="" if error else str(body.get("result", ""))[:300], shown="" if error else shown(str(body.get("result", ""))[:300]), error=str(error)[:200] if error else "",
                           ref=0 if error else int(body.get("variablesReference", 0) or 0), type=body.get("type", "") if not error else "")
                self.changed.emit()
            args = {"expression": expr, "context": "watch"}
            if self._frame >= 0:
                args["frameId"] = self._frame
            self._client.request("evaluate", args, got)

    def expandWatch(self, i: int) -> None:
        """Open (or close) what a watched value holds."""
        at = next((k for k, r in enumerate(self._watch_rows) if r.get("watch") == i and r["depth"] == 0), -1)
        if at < 0 or self._client is None or not self._watch_rows[at].get("ref"):
            return
        self._tree("_watch_rows", at)

    # -------------------------------------------------------------- a value under the pointer
    def hover(self, expression: str) -> None:
        """What an expression under the pointer holds, while the program is paused (hoverValue, once it's known)."""
        expression = expression.strip()
        if self._client is None or self._state != "stopped" or not expression or len(expression) > 200:
            if self._hover != ("", ""):
                self._hover = ("", "")
                self.changed.emit()
            return

        def got(body, error):
            self._hover = (expression, "" if error else str(body.get("result", ""))[:600])
            self.hovered.emit(*self._hover)
            self.changed.emit()
        args = {"expression": expression, "context": "hover" if self._caps.get("supportsEvaluateForHovers", True) else "repl"}
        if self._frame >= 0:
            args["frameId"] = self._frame
        self._client.request("evaluate", args, got)

    def local_values(self) -> dict:
        """The current frame's first scope (its locals) as name -> value, for the values shown beside the code."""
        out, inside = {}, False
        for row in self._rows:
            if row["depth"] == 0:
                if inside:
                    break
                inside = row.get("open", False)
                continue
            if inside and row["depth"] == 1:
                out[row["name"]] = row["value"]
        return out

    # -------------------------------------------------------------- threads, running to a line, changing a value
    def pickThread(self, thread_id: int) -> None:
        if self._client is None or self._state != "stopped" or thread_id == self._thread:
            return
        self._thread = thread_id
        self._fetch_stack()
        self.changed.emit()

    def run_to(self, path: str, line: int) -> bool:
        """Carry on to a line (a breakpoint there for this once), while paused."""
        if self._client is None or self._state != "stopped":
            return False
        self._temp = (path, line)
        self._send_breakpoints(path)
        self._go("continue")
        return True

    def setValue(self, parent: int, name: str, value: str) -> None:
        """Give a variable another value in the paused program (where the debugger can)."""
        if self._client is None or self._state != "stopped" or not self._caps.get("supportsSetVariable"):
            self._say("This debugger can't change a variable's value." if self._caps and not self._caps.get("supportsSetVariable") else "Pause the program first.", "error")
            return

        def got(body, error):
            if error:
                self._say(f"Couldn't set {name}: {error}", "error")
                return
            for row in self._rows:
                if row.get("parent") == parent and row["name"] == name:
                    row["value"] = str(body.get("value", value))[:300]
            self._say(f"{name} = {body.get('value', value)}", "result")
            self._evaluate_watch()
            self.changed.emit()
        self._client.request("setVariable", {"variablesReference": int(parent), "name": name, "value": value}, got)

    def _say(self, text: str, kind: str = "console") -> None:
        for line in text.rstrip("\n").split("\n"):
            self._console.append({"text": line, "kind": kind})
        self.printed.emit()

    # -------------------------------------------------------------- starting and stopping
    def start(self, argv: list, launch: dict, name: str, cwd: str, request: str = "launch", what: str = "", helper=None, after: list = (), paths=None) -> None:
        """Start a program under the debugger ("launch"), or join one already running ("attach": stopping the
        debugger then leaves the program running). `helper` is a process that must live as long as the session (the
        ssh that runs the program on another computer); `after` are commands for the debugger's own prompt once it
        has joined (GDB's "set substitute-path …"). `paths` is (there, here): two functions turning a file's path
        on this computer into its path where the debugger runs (another computer, a container) and back."""
        keep, self._keep_console = getattr(self, "_keep_console", False), False
        self.stop(quiet=True)
        self._console, self._frames, self._rows, self._open = (self._console if keep else []), [], [], set()
        self._caps, self._told, self._bp_ids, self._verified, self._temp, self._threads, self._exception = {}, set(), {}, {}, None, [], ""
        self._adapter, self._state, self._reason, self._configured = name, "starting", "", False
        self._awaiting_game = name == "Godot" and request == "launch"
        self._launch = (argv, launch, name, cwd, request, what, None, tuple(after), paths)
        self._there, self._here = paths or ((lambda p: p), (lambda p: p))
        self._request, self._helper, self._after, self._joined = request, helper, list(after), False
        self._say((f"Attaching to {what or 'the program'} with {name}…" if request == "attach" else f"Starting {what or launch.get('program', '')} with {name}…"), "info")
        self._client = self._make_client(argv, cwd)
        self._client.event.connect(self._event)
        self._client.gone.connect(self._ended)
        self._client.request("initialize", {"clientID": "huginn-code", "clientName": "Sunna Forge", "adapterID": name.lower(), "pathFormat": "path",
                                            "linesStartAt1": True, "columnsStartAt1": True, "supportsVariableType": True, "supportsRunInTerminalRequest": False,
                                            "locale": "en"}, self._initialized)
        self.changed.emit()

    def _initialized(self, body: dict, error) -> None:
        if error:
            self._fail(f"The debugger didn't start: {error}")
            return
        self._caps = body if isinstance(body, dict) else {}
        self._exc_filters = []
        for f in self._caps.get("exceptionBreakpointFilters") or []:
            if isinstance(f, dict) and f.get("filter"):
                fid = str(f["filter"])
                self._exc_filters.append({"filter": fid, "label": str(f.get("label") or fid), "about": str(f.get("description") or ""),
                                          "on": self._exc_choice.get(fid, bool(f.get("default", False)))})
        self.changed.emit()
        attach = self._request == "attach"

        def started(body, error):
            if attach and self._adapter == "Godot":
                if error == "not_running":
                    self._fail("No game is connected to the editor. " + GODOT_ATTACH_HELP)
                    return
                if not error:
                    self._say("Attached. If the game started paused, press F5 once to continue.", "info")
            if error:
                self._fail((f"Couldn't attach: {error}" + (". " + ptrace_note() if "ptrace" in str(error).lower() or "permitted" in str(error).lower() else "")) if attach
                           else f"The program didn't start: {error}")
                return
            if self._awaiting_game and self._early_exit:
                self._launch_timer.start(GODOT_LAUNCH_GRACE_MS)
            self._awaiting_game = False
            for line in self._after:                                   # (GDB's own commands, at its prompt)
                self._client.request("evaluate", {"expression": line, "context": "repl"}, lambda b, e: None)
        self._client.request(self._request, self._launch[1], started)

    def _configure(self) -> None:
        self._configured = True                                         # (before sending: run_to's and the gutter's checks)
        for path in list(self._breakpoints):
            self._send_breakpoints(path)
        self._send_functions()
        self._send_exceptions()
        self._client.request("configurationDone", {}, lambda b, e: None)
        self._state = "running"
        self.changed.emit()

    def _tell_once(self, what: str, text: str) -> None:
        if what not in self._told:
            self._told.add(what)
            self._say(text, "info")

    def _send_breakpoints(self, path: str) -> None:
        entries = self._breakpoints.get(path, {})
        caps, sent = self._caps, []
        for line, b in sorted(entries.items()):
            if not b["on"]:
                continue
            item = {"line": line + 1}
            if b["log"]:
                if not caps.get("supportsLogPoints"):
                    # (a logpoint that stopped instead would be a breakpoint nobody asked for: it's left out)
                    self._tell_once("log", f"{self._adapter} can't log messages at breakpoints, so logpoints are left out while it runs.")
                    continue
                item["logMessage"] = b["log"]
            if b["condition"]:
                if caps.get("supportsConditionalBreakpoints"):
                    item["condition"] = b["condition"]
                else:
                    self._tell_once("condition", f"{self._adapter} can't check conditions: breakpoints with one stop every time.")
            if b["hit"]:
                if not caps.get("supportsHitConditionalBreakpoints"):
                    self._tell_once("hit", f"{self._adapter} can't count hits: breakpoints with a hit count stop every time.")
                elif self._adapter == "GDB":
                    # GDB takes the number as how many times to pass by first (5 stops on the sixth); VS Code's 5 is
                    # the fifth, as debugpy and LLDB count. Only a plain number is understood there.
                    n = re.fullmatch(r"\s*(?:==\s*)?(\d+)\s*", b["hit"])
                    if n:
                        item["hitCondition"] = str(max(0, int(n.group(1)) - 1))
                    else:
                        self._tell_once("hit-form", "GDB counts hits only as a plain number (5: the fifth time); a breakpoint with another kind of count stops every time.")
                else:
                    item["hitCondition"] = b["hit"]
            sent.append(item)
        temp = self._temp if self._temp and self._temp[0] == path else None
        if temp and not any(i["line"] == temp[1] + 1 for i in sent):
            sent.append({"line": temp[1] + 1})
        asked = [i["line"] - 1 for i in sent]

        def got(body, error):
            if error or self._client is None:
                return
            seen = {}
            for line, b in zip(asked, body.get("breakpoints", [])):
                seen[line] = bool(b.get("verified"))
                if b.get("id") is not None:
                    self._bp_ids[b["id"]] = (path, line)
            self._verified[path] = seen
            self.changed.emit()
        self._client.request("setBreakpoints", {"source": {"path": self._there(path) or path, "name": Path(path).name}, "breakpoints": sent,
                                                "lines": [i["line"] for i in sent]}, got)

    def _send_functions(self) -> None:
        if self._client is None:
            return
        on = [f for f in self._functions if f["on"]]
        if not self._caps.get("supportsFunctionBreakpoints"):
            if on:
                self._tell_once("functions", f"{self._adapter} can't stop at a function by name: those breakpoints wait for another debugger.")
            return
        rows = [dict({"name": f["name"]}, **({"condition": f["condition"]} if f["condition"] and self._caps.get("supportsConditionalBreakpoints") else {})) for f in on]
        self._client.request("setFunctionBreakpoints", {"breakpoints": rows}, lambda b, e: self._say(f"Function breakpoints: {e}", "error") if e else None)

    def _send_exceptions(self) -> None:
        if self._client is None or not self._exc_filters:
            return
        self._client.request("setExceptionBreakpoints", {"filters": [f["filter"] for f in self._exc_filters if f["on"]]}, lambda b, e: None)

    def _fail(self, text: str) -> None:
        self._say(text, "error")
        self.said.emit(text, True)
        self.stop(quiet=True)

    def build_first(self, argv: list, cwd: str, what: str, then) -> None:
        """Build before debugging (C#'s dotnet build): its output in the console; `then` once it has worked."""
        self.stop(quiet=True)
        self._console, self._state, self._adapter = [], "starting", ""
        self._reason = f"Building {what}…"
        self._say("Building first: " + " ".join(argv), "info")
        proc = self._make_process()

        def out(stream, line):
            if self._building is proc and line.strip():
                self._say(line, "error" if ": error " in line else "out")

        def done(code, _status=None):
            if self._building is not proc:
                return                                              # (stopped while it built)
            self._building = None
            if code == 0:
                self._keep_console = True
                self._state, self._reason = "idle", ""
                then()
            else:
                self._say("The build failed: the errors are above. Fix them, then press F5 again.", "error")
                self.said.emit("The build failed: see the Debug console.", True)
                self._idle()
        proc.line.connect(out)
        proc.finished.connect(done)
        self._building = proc
        try:
            proc.start(argv, cwd=cwd)
        except OSError as error:
            self._say(str(error), "error")
            done(127)
            return
        self.changed.emit()

    def stop(self, quiet: bool = False) -> None:
        building, self._building = getattr(self, "_building", None), None
        if building is not None:
            building.dispose()
            if not quiet:
                self._say("Stopped the build.", "info")
        if self._client is not None:
            client, self._client = self._client, None
            terminate = self._request != "attach"
            confirmed = False
            try:
                confirmed = client.disconnect_adapter(terminate, godot=self._adapter == "Godot")
            except RuntimeError:
                pass
            client.stop()
            if not quiet and not confirmed:
                self._say("The debugger didn't confirm disconnecting. Check the game in the editor.", "error")
            elif not quiet:
                self._say("Stopped." if terminate else "Detached: the program is still running.", "info")
        self._end_helper()
        self._idle()

    def _idle(self) -> None:
        self._launch_timer.stop()
        self._awaiting_game = self._early_exit = False
        self._state, self._frames, self._rows, self._where, self._frame = "idle", [], [], ("", -1), -1
        self._threads, self._exception, self._hover, self._temp = [], "", ("", ""), None
        self._evaluate_watch()
        self.changed.emit()

    def restart(self) -> None:
        if self._launch and getattr(self, "_request", "launch") == "launch":
            self.start(*self._launch[:4], paths=self._launch[8])

    def _end_helper(self) -> None:
        helper, self._helper = getattr(self, "_helper", None), None
        if helper is not None:
            try:
                helper.terminate()
                helper.wait(2)
            except Exception:                                         # noqa: BLE001 (gone already, or not ours to wait for)
                try:
                    helper.kill()
                except Exception:                                     # noqa: BLE001
                    pass

    def _ended(self) -> None:
        self._end_helper()
        if self._client is not None:
            self._client.stop()
            self._client = None
            self._say("The program finished.", "info")
        self._idle()

    # -------------------------------------------------------------- what the program tells us
    def _game_missing(self) -> None:
        # A launch acknowledgement alone doesn't mean the game connected.
        message = "The game seems to have exited before connecting. Check Godot’s output."
        self._say(message, "error")
        self.said.emit(message, True)
        self._event("terminated", {})

    def _event(self, name: str, body: dict) -> None:
        # Godot can report the previous game exiting before announcing this one.
        if self._awaiting_game and name in ("exited", "terminated"):
            self._early_exit = True
            return
        if name in ("process", "stopped"):
            # When Godot replaces its kept-open server, it clears the DAP breakpoint
            # IDs but leaves the game breakpoints armed. Without IDs a hit pauses
            # the game silently. Restore the mapping once the new process exists.
            restore = name == "process" and self._early_exit and self._configured
            self._launch_timer.stop()
            self._awaiting_game = self._early_exit = False
            if restore:
                self._bp_ids.clear()
                for path in list(self._breakpoints):
                    self._send_breakpoints(path)
        if name == "initialized":
            self._configure()
        elif name == "stopped":
            if getattr(self, "_request", "launch") == "attach" and not getattr(self, "_joined", False) and body.get("reason") not in ("breakpoint", "step", "exception", "pause", "function breakpoint"):
                # GDB holds a program still when it joins it. Its breakpoints can be placed now that the program's
                # own files are known, and then it is let go on.
                self._joined = True
                for path in list(self._breakpoints):
                    self._send_breakpoints(path)
                self._thread = body.get("threadId") or self._thread or 1
                self._client.request("continue", {"threadId": self._thread}, lambda b, e: None)
                self._state = "running"
                self.changed.emit()
                return
            self._state = "stopped"
            reason = body.get("reason", "")
            self._reason = {"breakpoint": "Paused at a breakpoint", "step": "Paused after a step", "exception": "Paused on an exception",
                            "pause": "Paused", "entry": "Paused at the start", "function breakpoint": "Paused at a function",
                            "goto": "Paused at the line"}.get(reason, "Paused")
            if body.get("text") or body.get("description"):
                self._reason += ": " + (body.get("text") or body.get("description"))
            self._thread = body.get("threadId") or self._thread or 1
            if self._temp is not None:                                 # (run to a line: its one-time breakpoint goes)
                path, self._temp = self._temp[0], None
                self._send_breakpoints(path)
            self._exception = ""
            if reason == "exception":
                self._exception = str(body.get("text") or body.get("description") or "An exception")[:400]
                if self._caps.get("supportsExceptionInfoRequest"):
                    def info(b, e):
                        if not e and self._client is not None:
                            what = b.get("exceptionId") or ""
                            said = b.get("description") or (b.get("details") or {}).get("message") or ""
                            self._exception = (f"{what}: {said}" if what and said and what not in said else said or what or self._exception)[:400]
                            self.changed.emit()
                    self._client.request("exceptionInfo", {"threadId": self._thread}, info)
            self._fetch_stack()
            self._fetch_threads()
            self.changed.emit()
        elif name == "continued":
            self._state, self._frames, self._rows, self._where, self._exception, self._hover = "running", [], [], ("", -1), "", ("", "")
            self._evaluate_watch()
            self.changed.emit()
        elif name == "breakpoint":
            b = body.get("breakpoint") or {}
            place = self._bp_ids.get(b.get("id"))
            if place is not None and "verified" in b:
                self._verified.setdefault(place[0], {})[place[1]] = bool(b.get("verified"))
                self.changed.emit()
        elif name == "output":
            cat = body.get("category", "console")
            if cat != "telemetry" and body.get("output"):
                self._say(body["output"], {"stderr": "error", "stdout": "out", "important": "error"}.get(cat, "console"))
        elif name in ("terminated", "exited"):
            if name == "exited":
                self._say(f"The program finished (exit code {body.get('exitCode', 0)}).", "info")
            if name == "terminated":
                if self._client is not None:
                    client, self._client = self._client, None
                    client.stop()
                self._end_helper()
                self._idle()
        elif name == "thread" and body.get("reason") == "started" and not self._thread:
            self._thread = body.get("threadId", 1)

    def _fetch_threads(self) -> None:
        def got(body, error):
            if error or self._client is None:
                return
            self._threads = [{"id": t.get("id"), "name": str(t.get("name") or f"Thread {t.get('id')}")[:80]} for t in body.get("threads", []) if t.get("id") is not None][:200]
            self.changed.emit()
        self._client.request("threads", {}, got)

    def _fetch_stack(self) -> None:
        def got(body, error):
            if error or self._client is None:
                return
            frames = []
            for f in body.get("stackFrames", []):
                src = f.get("source") or {}
                if src.get("path"):
                    src = dict(src, path=self._here(src["path"]) or src["path"])       # (a file over there that isn't in the project keeps its own path)
                frames.append({"id": f.get("id"), "name": f.get("name", "?"), "file": src.get("path", ""), "short": Path(src.get("path", "") or src.get("name", "")).name,
                               "line": max(0, int(f.get("line", 1)) - 1)})
            self._frames = frames
            mine = next((f for f in frames if f["file"]), frames[0] if frames else None)
            if mine:
                self.selectFrame(mine["id"])
            self.changed.emit()
        self._client.request("stackTrace", {"threadId": self._thread, "startFrame": 0, "levels": 40}, got)

    def selectFrame(self, frame_id: int) -> None:
        f = next((x for x in self._frames if x["id"] == frame_id), None)
        if f is None or self._client is None:
            return
        self._frame = frame_id
        self._where = (f["file"], f["line"])
        if f["file"]:
            self.landed.emit(f["file"], f["line"])
        self._open = set()

        def got(body, error):
            if error or self._client is None:
                return
            scopes = body.get("scopes", [])
            self._rows = [{"ref": s.get("variablesReference", 0), "name": s.get("name", ""), "value": "", "type": "", "depth": 0, "scope": True,
                           "expandable": s.get("variablesReference", 0) > 0, "open": False} for s in scopes]
            self.changed.emit()
            for row in self._rows:                                   # open the first scope (the locals) straight away
                if row["expandable"] and not s_is_big(row["name"]):
                    self.expand(row["ref"])
                    break
        self._client.request("scopes", {"frameId": frame_id}, got)
        self._evaluate_watch()
        self.changed.emit()

    def expand(self, ref: int) -> None:
        """Open (or close) a scope or a variable that holds others."""
        if self._client is None or ref <= 0:
            return
        at = next((i for i, r in enumerate(self._rows) if r["ref"] == ref), -1)
        if at >= 0:
            self._tree("_rows", at)

    def _tree(self, which: str, at: int) -> None:
        """Open or close row `at` of a list of rows (which: "_rows", the variables, or "_watch_rows"): what it
        holds is fetched and put under it, a level deeper."""
        rows = getattr(self, which)
        row = rows[at]
        if row.get("loading"):
            return
        put = lambda new: setattr(self, which, new)                   # noqa: E731
        if row.get("open"):                                          # close: drop everything deeper that follows
            end = at + 1
            while end < len(rows) and rows[end]["depth"] > row["depth"]:
                end += 1
            row["open"] = False
            put(rows[:at + 1] + rows[end:])
            self.changed.emit()
            return
        ref = row.get("ref", 0)
        client = self._client
        row["loading"] = True

        def got(body, error):
            row.pop("loading", None)
            if self._client is not client:
                return
            current = getattr(self, which)
            i = next((k for k, r in enumerate(current) if r is row), -1)
            if i < 0:
                return
            if error:
                if self._adapter == "Godot":
                    name = row.get("name") or row.get("expr") or "this value"
                    self.said.emit(f"Godot couldn't show the contents of {name}. Click it to try again.", True)
                return
            kids = [{"ref": v.get("variablesReference", 0), "name": v.get("name", ""), "value": str(v.get("value", ""))[:300], "shown": shown(str(v.get("value", ""))[:300]), "type": v.get("type", ""),
                     "depth": row["depth"] + 1, "scope": False, "expandable": v.get("variablesReference", 0) > 0, "open": False, "parent": ref,
                     "expr": v.get("evaluateName") or v.get("name", ""), "error": ""}
                    for v in body.get("variables", []) if not (v.get("name", "").startswith("__") and v.get("name", "").endswith("__")) and v.get("name") != "special variables"]
            row["open"] = True
            put(current[:i + 1] + kids[:500] + current[i + 1:])
            # Godot groups script fields under Members alongside engine categories.
            # Follow only this one level, even for objects that refer to themselves.
            if self._adapter == "Godot" and row.get("type") == "Object":
                for offset, child in enumerate(kids[:500], 1):
                    if child["type"] == "Category" and child["name"] == "Members" and child["expandable"]:
                        self._tree(which, i + offset)
                        break
            self.changed.emit()

        def fetch():
            client.request("variables", {"variablesReference": ref}, got)

        # Godot 4.8 can time out on a member object until it has inspected the
        # owning instance. Ask for self first, without opening its row or recursively
        # fetching its children. Only inspect objects when the person asks to.
        if self._adapter == "Godot" and row.get("type") == "Object":
            owner = next((r for r in rows if r.get("name") == "self" and r.get("parent") == row.get("parent")
                          and r.get("type") == "Object" and r.get("ref")), None)
            if owner and owner["ref"] != ref and not owner.get("open"):
                def inspected(_body, _error):
                    # The frame may have changed while Godot inspected self.
                    if self._client is client and any(r is row for r in getattr(self, which)):
                        fetch()
                client.request("variables", {"variablesReference": owner["ref"]}, inspected)
                return
        fetch()

    # -------------------------------------------------------------- stepping
    def _go(self, command: str) -> None:
        if self._client is None or (self._state != "stopped" and command != "pause"):
            return
        args = {"threadId": self._thread}
        self._client.request(command, args, lambda b, e: self._say(f"{command} didn't work: {e}", "error") if e else None)
        if command != "pause":
            self._state, self._frames, self._rows, self._where = "running", [], [], ("", -1)
            self.changed.emit()

    def resume(self) -> None:
        # A hand-started game can be waiting without a DAP stopped event.
        if self._client and self._adapter == "Godot" and self._request == "attach" and self._state == "running":
            self._client.request("continue", {"threadId": 1})
            return
        self._go("continue")

    def stepOver(self) -> None:
        self._go("next")

    def stepIn(self) -> None:
        self._go("stepIn")

    def stepOut(self) -> None:
        self._go("stepOut")

    def pause(self) -> None:
        self._go("pause")

    def evaluate(self, expression: str) -> None:
        """Work out an expression in the stopped program (or say it can't while it runs)."""
        expression = expression.strip()
        if not expression:
            return
        self._say("› " + expression, "input")
        if self._client is None:
            self._say("Nothing is being debugged.", "error")
            return

        def got(body, error):
            self._say(str(error) if error else str(body.get("result", "")), "error" if error else "result")
        args = {"expression": expression, "context": "repl"}
        if self._frame >= 0:
            args["frameId"] = self._frame
        self._client.request("evaluate", args, got)

    def clearConsole(self) -> None:
        self._console = []
        self.printed.emit()


class Debugger(DebuggerModel):
    def __init__(self, loop: Loop):
        self.changed = Event()
        self.printed = Event()
        self.said = Event()
        self.landed = Event()
        self.hovered = Event()
        self._setup(loop)
