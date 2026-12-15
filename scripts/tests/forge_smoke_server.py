"""Pipe peers for the headless Forge session. No listener or installed engine."""
from itertools import count
import json
import sys
from pathlib import Path


def requests():
    stream = sys.stdin.buffer
    while header := stream.readline():
        name, size = header.split(b":", 1)
        assert name == b"Content-Length" and stream.readline() == b"\r\n"
        yield json.loads(stream.read(int(size)))


sequence = count(1)


def send(**message):
    if "type" in message:
        message["seq"] = next(sequence)
    data = json.dumps(message).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
    sys.stdout.buffer.flush()


def language_server():
    uri = None
    changed = False
    definition = {"start": {"line": 1, "character": 4}, "end": {"line": 1, "character": 10}}
    for request in requests():
        method = request["method"]
        params = request.get("params") or {}
        result = None
        if method == "exit":
            return
        if method == "initialize":
            result = {"capabilities": {"hoverProvider": True, "definitionProvider": True, "completionProvider": {}}}
        elif method == "textDocument/didOpen":
            doc = params["textDocument"]
            assert doc["languageId"] == "gdscript" and "print(health)" not in doc["text"]
            uri = doc["uri"]
        elif method == "textDocument/didChange":
            doc = params["textDocument"]
            assert doc["uri"] == uri and doc["version"] == 2
            assert params["contentChanges"][0]["text"].endswith("\tprint(health)\n")
            changed = True
            diagnostic = {"range": definition, "severity": 2, "message": "Consider a type annotation"}
            send(jsonrpc="2.0", method="textDocument/publishDiagnostics", params={"uri": uri, "diagnostics": [diagnostic]})
        elif method in ("textDocument/completion", "textDocument/hover", "textDocument/definition"):
            assert changed and params["textDocument"]["uri"] == uri and params["position"]["line"] == 3
            if method == "textDocument/completion":
                result = [{"label": "health", "detail": "current hit points"}]
            elif method == "textDocument/hover":
                result = {"contents": "health: int"}
            else:
                result = {"uri": uri, "range": definition}
        if "id" in request:
            send(jsonrpc="2.0", id=request["id"], result=result)


def debug_adapter():
    project = source = None
    for request in requests():
        command = request["command"]
        args = request.get("arguments", {})
        body = {}
        if command == "initialize":
            body = {"supportsConfigurationDoneRequest": True}
        elif command == "launch":
            assert args["scene"] == "main" and args["type"] == "godot"
            project = Path(args["project"])
            assert (project / "project.godot").is_file()
        elif command == "setBreakpoints":
            source = args["source"]
            assert Path(source["path"]) == project / "player.gd"
            assert args["breakpoints"] == [{"line": 4}]
            body = {"breakpoints": [{"verified": True, "line": 4}]}
        elif command == "threads":
            body = {"threads": [{"id": 1, "name": "Main"}]}
        elif command == "stackTrace":
            body = {"stackFrames": [{"id": 4, "line": 4, "column": 2, "name": "_ready", "source": source}]}
        elif command == "scopes":
            assert args["frameId"] == 4
            body = {"scopes": [{"name": "Locals", "variablesReference": 1}]}
        elif command == "variables":
            assert args["variablesReference"] == 1
            body = {"variables": [{"name": "health", "type": "int", "value": "7", "variablesReference": 0}]}
        elif command == "evaluate":
            assert args["frameId"] == 4 and args["expression"] == "health + 1" and args["context"] == "watch"
            body = {"result": "8", "variablesReference": 0}
        elif command == "disconnect":
            assert args["terminateDebuggee"]
        send(type="response", request_seq=request["seq"], success=True, command=command, body=body)
        if command == "launch":
            send(type="event", event="initialized")
        elif command == "configurationDone":
            assert source is not None
            send(type="event", event="process", body={"name": "Sample"})
            send(type="event", event="stopped", body={"threadId": 1, "reason": "breakpoint"})
        elif command == "disconnect":
            return


if __name__ == "__main__":
    {"lsp": language_server, "dap": debug_adapter}[sys.argv[1]]()
