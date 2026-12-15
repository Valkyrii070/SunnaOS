"""One Forge project from open to save, without either window toolkit."""
import json
import os
import sys
import tempfile
from pathlib import Path
from time import monotonic
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
for name in ("PySide6", "shiboken6", "gi", "huginn_app", "forge_qml", "forge_gtk"):
    sys.modules[name] = None

home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_CONFIG_HOME=home.name, XDG_DATA_HOME=home.name, XDG_CACHE_HOME=home.name)
import huginn_debug
import huginn_lsp_tcp
import huginn_store
from forge_core.document import Document
from forge_core.editor_api import Editor
from forge_core.loop_headless import HeadlessLoop
from forge_core.workspace import Workspace
from surface_standin import StandIn

SERVER = str(Path(__file__).resolve().with_name("forge_smoke_server.py"))
COMMAND = "printf 'sample built\\n'"
TIME_LIMIT = 30
start = monotonic()
loop = HeadlessLoop()
workspace = Workspace(loop)
debug = workspace._dbg
root = Path(home.name) / "Sample"
root.mkdir()
player = root / "player.gd"
player.write_text("extends Node\nvar health = 7\nfunc _ready():\n")
(root / "project.godot").write_text('config_version=5\n[application]\nconfig/name="Sample"\nrun/main_scene="res://main.tscn"\n')
(root / "main.tscn").write_text('[gd_scene format=3]\n[node name="Player" type="Node"]\n')
(root / ".huginn-tasks.json").write_text(json.dumps([{"name": "Sample", "command": COMMAND}]))
surface = StandIn()
questions, messages, jumps = [], [], []
workspace.askTrust.connect(questions.append)
workspace.said.connect(lambda text, bad: messages.append(text))


def wait_for(label, ready):
    remaining = TIME_LIMIT - (monotonic() - start)
    assert remaining > 0 and loop.run_until(ready, min(5, remaining)), (label, messages, debug.console[-3:])


def open_tab(path, focus, line, column):
    # The window normally owns tab creation and maps navigation back to the editor.
    assert path == str(player) and focus
    if workspace._docs:
        jumps.append((line, column))
        return
    doc = Document(path)
    doc.load()
    workspace._docs.append(doc)
    workspace.select(0)
    doc.changed.connect(lambda *args: workspace._pending.add(0))
    surface.editor = Editor(doc, surface)
    surface.editor.attach()
    workspace.fileOpened.emit(doc)


def save_tab(index, force):
    # Supply the window's persistence callback for this single UTF-8 fixture.
    doc = workspace._docs[index]
    assert doc.path == str(player) and not force

    def write(version):
        huginn_store.write_text(player, doc.text)
        doc.saved, doc.saved_version = doc.text, version

    doc.flush(write)
    assert doc.saved_version == surface.version and player.read_text() == surface.text
    return ""


workspace.fileRequested.connect(open_tab)
workspace.save = save_tab
workspace._pending = set()


def peer(protocol):
    return [sys.executable, "-I", "-u", SERVER, protocol]


def session():
    workspace.openFolder(str(root))
    workspace.openFile(str(player))
    wait_for("language helper trust", lambda: bool(questions))
    assert questions.pop()["languageServers"]
    workspace.trustAnswer(True)
    doc = workspace._docs[0]
    client = workspace._client_for(doc, start=False)
    wait_for("language server initialization", lambda: client.up)
    surface.type([(doc.length16, doc.length16, "\tprint(health)\n")])
    assert doc.dirty and doc.text == surface.text and player.read_text() == doc.saved

    completions, hovers = [], []
    workspace.completions.connect(lambda tab, rows: completions.extend(rows))
    workspace.hoverText.connect(lambda tab, text: hovers.append(text))
    workspace.complete(0, 3, 10)
    workspace.hover(0, 3, 9, "")
    workspace.definition(0, 3, 9)
    wait_for("language replies", lambda: completions and hovers and jumps and doc.problems)
    assert any(item["label"] == "health" and item["detail"] == "current hit points" for item in completions)
    assert hovers == ["health: int"] and jumps == [(1, 4)]
    assert doc.problems[0]["line"] == 1 and doc.problems[0]["message"] == "Consider a type annotation"
    print("Opened player.gd. Completion, hover, definition and diagnostics used the unsaved change.")

    workspace.toggleBreakpoint(0, 3)
    assert workspace.breakpointsOf(0) == [3]
    # Headless builds refuse dirty files. Save the launch input and verify a
    # second, still-in-flight edit after Stop.
    assert workspace.save(0, False) == ""
    built = []
    workspace.build.finished.connect(lambda *result: built.append(result))
    workspace.build.run("own:0")
    assert questions.pop()["command"] == COMMAND
    workspace.trustAnswer(True)
    wait_for("build", lambda: bool(built))
    assert built == [("own:0", 0)] and "sample built" in workspace.build.output()

    _, launch, name = huginn_debug.godot_for(root, reachable=lambda host, port: True)
    with patch.object(huginn_debug, "godot_for", return_value=(peer("dap"), launch, name)):
        workspace.debugGame("godot")
    wait_for("breakpoint and locals", lambda: debug.state == "stopped" and len(debug.variables) >= 2)
    frame = debug.frames[0]
    assert (frame["name"], frame["file"], frame["line"]) == ("_ready", str(player), 3)
    assert debug.whereLine == 3 and debug.reason == "Paused at a breakpoint"
    assert any(row.get("name") == "health" and row["value"] == "7" for row in debug.variables)
    debug.addWatch("health + 1")
    wait_for("watch", lambda: debug.watches[0]["value"] == "8")
    debug.stop()
    assert debug.state == "idle" and debug.console[-1]["text"] == "Stopped."
    print("Built, launched, stopped at the breakpoint, read the stack, locals and watch, then stopped the game.")

    surface.paused = True
    surface.type([(doc.length16, doc.length16, "# checked\n")])
    assert not doc.dirty and not player.read_text().endswith("# checked\n")
    assert workspace.save(0, False) == ""
    assert player.read_text().endswith("# checked\n") and doc.saved_version == 3 and not doc.dirty


# Substitute only the two editor transports. Workspace still owns the trust
# prompt, protocol clients, message handling, breakpoint setup and shutdown.
language_client = workspace.language_client
try:
    with patch.object(huginn_lsp_tcp, "port_open", return_value=True), \
            patch.object(huginn_lsp_tcp, "listener_mine", return_value=True), \
            patch.object(workspace, "language_client", lambda argv, folder, lang: language_client(peer("lsp"), folder, lang)):
        session()
finally:
    debug.stop(quiet=True)
    clients = list(filter(None, workspace._servers.values()))
    workspace._close_all()
    workspace.build.dispose()
    workspace.studio.dispose()
    try:
        wait_for("language server shutdown", lambda: all(not client.alive for client in clients))
    finally:
        loop.close()
        home.cleanup()
elapsed = monotonic() - start
assert elapsed < TIME_LIMIT
print(f"Saved the last edit and closed the session without Qt in {elapsed:.2f} s.")
