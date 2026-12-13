#!/usr/bin/env python3
"""What the top bar calls the window in front. Sunna's own windows that are no app (the Save window, a password question)
were called Huginn, as the browser is: their ids begin with its id.  Usage: shell_window_names_test.py <repo root>   (not as root)"""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

if os.geteuid() == 0:
    sys.exit("not as root")
root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = tempfile.mkdtemp(prefix="window-names-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_STATE_HOME=home + "/s", QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(root / "shell"), str(root / "apps")]
from PySide6.QtGui import QGuiApplication  # noqa: E402

from huginn_system import System  # noqa: E402

qt = QGuiApplication([])
system = System(True)
system._apps = SimpleNamespace(all=[{"name": "Huginn", "id": "huginn", "wm": "huginn", "exec": "huginn %U"},
                                    {"name": "Files", "id": "huginn-files", "wm": "huginn-files", "exec": "python3 huginn_app.py files"},
                                    {"name": "Steam", "id": "steam", "wm": "", "exec": "/usr/bin/steam %U"}])
for window, name in (("huginn", "Huginn"), ("huginn-files", "Files"), ("huginn-files-chooser", "Sunna OS"), ("huginn-files-question", "Sunna OS"), ("huginn-authenticate", "Sunna OS"),
                     ("huginn-pinentry", "Sunna OS"), ("steamwebhelper", "Steam"), ("org.nobody.Knows", "")):
    assert system.app_for_window(window) == name, (window, system.app_for_window(window))
print("ok   each window is called what it belongs to")
