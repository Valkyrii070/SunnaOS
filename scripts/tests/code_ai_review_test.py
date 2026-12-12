"""Forge AI review and redaction with fake model replies and fake secrets."""
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication, QObject
import huginn_ai as ai
import huginn_code_ai as project

app = QCoreApplication([])


def wait(check):
    deadline = time.monotonic() + 4
    while not check() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert check()


class Host(QObject):
    def __init__(self, root):
        super().__init__()
        self._root, self._roots = root, [root]
        self._docs = [SimpleNamespace(path=str(root / "settings.py"), problems=[], text='api_key = "fake-file-value"')]
        self.files = ["settings.py", "other.py"]

    def _all_files(self):
        return self.files

    def _abs(self, rel):
        return self._root / rel

    def _name_of(self, path):
        return str(Path(path).relative_to(self._root))

    def openFile(self, path, focus):
        pass


with TemporaryDirectory() as temp:
    root = Path(temp)
    (root / "other.py").write_text("password = 'fake-search-value' # searchable\n")
    host = Host(root)
    panel = project.ProjectAI(host)
    target = root / "new.py"
    panel._props = [{"state": "waiting", "abs": target, "rel": "new.py", "isNew": True,
                     "blocks": [("", 'api_key = "[redacted]"')]}]
    assert "placeholder" in panel.apply(0) and not target.exists()
    existing = Path(host._docs[0].path)
    original = host._docs[0].text
    existing.write_text(original, encoding="utf-8")
    host._docs[0].read_only = False
    panel._props = [{"state": "waiting", "abs": existing, "rel": existing.name, "isNew": False,
                     "blocks": [(original, 'api_key = "[redacted]"')]}]
    assert "placeholder" in panel.apply(0)
    assert existing.read_text(encoding="utf-8") == original and host._docs[0].text == original
    panel._props = []
    assert panel.checkRedactionEdit('print("hello")', 'print("[redacted]")')
    assert panel.checkRedactionEdit("", project.REDACTION_MARKERS[1])
    assert not panel.checkRedactionEdit("[redacted]", "[redacted] plus harmless text")
    calls = []

    def fake_chat(cfg, msgs, on_text):
        calls.append([dict(m) for m in msgs])
        return "FIND searchable" if len(calls) == 1 else "Done"

    with patch.object(ai, "ready", return_value=True), patch.object(ai, "load_config", return_value={"provider": "openai"}):
        panel._chat = fake_chat
        panel.ask("Check the code", {"tab": 0, "selected": "fake-file"})
        app.processEvents()
        assert not calls, "Cloud chat started without approval"
        wait(lambda: getattr(panel, "preview", ""))
        assert "fake-file" not in panel.preview and "[redacted]" in panel.preview
        new = root / "later.py"
        new.write_text('password = "fake-later-value" # searchable\n')
        host.files.append(new.name)
        panel.review(True)
        wait(lambda: not panel.busy)
        assert not panel.preview and len(calls) == 2 and all("fake-" not in str(msgs) for msgs in calls)
        assert any("Also sending" in row["text"] and "later.py" in row["text"] for row in panel.entries)
        panel.ask('Keep going, password = "fake-followup"', {})
        wait(lambda: not panel.busy)
        assert not panel.preview and len(calls) == 3 and "fake-followup" not in str(calls[-1])
        with patch.object(ai, "load_config", return_value={"provider": "anthropic"}):
            panel.ask("Change providers", {})
            wait(lambda: panel.preview)
            assert len(calls) == 3
            panel.review(False)
            wait(lambda: not panel.busy)
        panel.clear()
        panel.ask("Cancel this", {})
        wait(lambda: panel.preview)
        panel.review(False)
        wait(lambda: not panel.busy)
        assert len(calls) == 3
    local_configs = [{"provider": "local"}, {"provider": "custom", "custom": {"url": "http://127.0.0.1:8080/v1"}}]
    for count, local_cfg in enumerate(local_configs, 4):
        with patch.object(ai, "ready", return_value=True), patch.object(ai, "load_config", return_value=local_cfg):
            panel.ask("Ask locally", {"tab": 0})
            wait(lambda: not panel.busy)
            assert len(calls) == count and "fake-file-value" in str(calls[-1])

    cfg = {"enabled": True, "provider": "openai", "models": {"openai": "fake-model"}}
    with patch.object(ai, "load_config", return_value=cfg), patch.object(ai, "CONFIG", root / "fake"), patch.object(ai, "chat") as chat:
        direct = ai.make(surface="code")
        reviews = []
        done = []
        direct.reviewRequested.connect(lambda *args: reviews.append(args))
        direct.done.connect(lambda *args: done.append(args))
        extras = {"conversation": 1}
        ident = direct.ask("explain-code", 'password = "fake-selection-value"', extras)
        wait(lambda: reviews)
        assert not chat.called and "fake-selection-value" not in reviews[0][2]
        direct.review(ident, True)
        wait(lambda: chat.called)
        assert "fake-selection-value" not in str(chat.call_args)
        direct.ask("explain-code", 'password = "fake-again"', extras)
        wait(lambda: chat.call_count == 2)
        assert len(reviews) == 1 and "fake-again" not in str(chat.call_args)
        inline = direct.ask("complete-code", 'password = "fake-inline"', {})
        wait(lambda: any(row[0] == inline for row in done))
        assert chat.call_count == 2
        direct.setInlineCloud(True)
        direct.ask("complete-code", 'password = "fake-inline"', {})
        wait(lambda: chat.call_count == 3)
        assert "fake-inline" not in str(chat.call_args)
        direct.setInlineCloud(False)
        inline = direct.ask("complete-code", 'password = "fake-inline"', {})
        wait(lambda: any(row[0] == inline for row in done))
        assert chat.call_count == 3
        direct._cfg = {**cfg, "models": {"openai": "changed-model"}}
        next_job = direct.ask("explain-code", "Check this too", extras)
        wait(lambda: len(reviews) == 2)
        assert chat.call_count == 3
        direct.review(next_job, False)
print("Forge AI review and redaction pass.")
