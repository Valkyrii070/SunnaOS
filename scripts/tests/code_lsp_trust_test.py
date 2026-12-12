"""Forge's project decisions with fake language servers and a temporary profile."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/config", XDG_DATA_HOME=tmp + "/data",
                      XDG_CACHE_HOME=tmp + "/cache", QT_QPA_PLATFORM="offscreen")
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    import huginn_code as code

    app = QGuiApplication([])
    first, second = Path(tmp) / "first", Path(tmp) / "second"
    first.mkdir()
    second.mkdir()
    for root in (first, second):
        (root / "main.py").write_text("print('hello')\n")
        (root / "main.gd").write_text("extends Node\n")
    link = Path(tmp) / "alias"
    link.symlink_to(first, target_is_directory=True)
    with patch.object(code, "which", return_value="/fake/server"), patch.object(code, "LspClient") as server, \
            patch("huginn_lsp_tcp.port_open", return_value=True), patch("huginn_lsp_tcp.listener_mine", return_value=True):
        server.side_effect = lambda argv, root, lang, parent: MagicMock(root=root)
        backend = code.Code(target=str(first))
        prompts = []
        backend.askTrust.connect(prompts.append)
        backend.openFile(str(first / "main.py"))
        app.processEvents()
        assert not server.called, "A helper started before approval"
        assert prompts[-1]["folder"] == str(first)
        backend.trustAnswer(False)
        assert backend.tabs and not server.called
        backend.closeFolder()
        backend.openFolder(str(link))
        backend.openFile(str(first / "main.gd"))
        app.processEvents()
        assert len(prompts) == 1 and not server.called
        backend.closeFolder()
        backend.openFolder(str(second))
        backend.openFile(str(second / "main.gd"))
        app.processEvents()
        assert prompts[-1]["folder"] == str(second) and not server.called
        backend.trustAnswer(True)
        assert server.call_count == 1
        backend.openFile(str(second / "main.py"))
        client = backend._client_for(backend._docs[-1], start=False)
        backend._helper_stopped("Python", client)
        assert server.call_count == 3 and len(prompts) == 2
        running = [c for c in backend._servers.values() if c]
        backend.changeLanguageTrust()
        backend.trustAnswer(False)
        assert all(c.stop.called for c in running) and not backend._servers
        backend.changeLanguageTrust()
        backend.trustAnswer(True)
        assert server.call_count == 5
        backend.changeLanguageTrust()
        backend.dismissTrust()
        assert backend._state["lsp_trust"][str(second)] is True
        asked = len(prompts)
        page = (repo / "apps/qml/Code.qml").read_text(encoding="utf-8")
        handler = page.split("    Connections { target: win\n        function onSheetChanged()", 1)[1].split("\n    }", 1)[0]
        engine = QQmlEngine()
        engine.rootContext().setContextProperty("Backend", backend)
        component = QQmlComponent(engine)
        component.setData(("import QtQuick\nItem { id: win; property var sheet; property var trustSheet: null\n"
                           "function replaceSheet() { sheet = ({trust: true}); sheet = ({kind: 'open'}) }\n"
                           "Connections { target: win\nfunction onSheetChanged()" + handler + "\n}\n}").encode(), QUrl())
        dialog = component.create()
        assert dialog is not None, component.errorString()
        assert not backend._trusted("Test", "test-command", lambda: None)
        dialog.replaceSheet()
        assert not backend._trusted("Test", "test-command", lambda: None)
        assert len(prompts) == asked + 2
        backend.dismissTrust()
        backend.closeFolder()
        reopened = code.Code(target=str(link))
        reopened.openFile(str(first / "main.py"))
        assert server.call_count == 5
        reopened.closeFolder()
print("Forge language server trust passes.")
