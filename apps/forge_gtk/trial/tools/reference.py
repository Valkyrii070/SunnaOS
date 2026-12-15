"""Developer-only reference export. Run from the repository with its Qt venv."""
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QGuiApplication, QTextDocument
from forge_core.languages import LANGS
from huginn_code import CodeStyler

app = QGuiApplication([])
sample = (ROOT / "player.gd").read_bytes()
doc = QTextDocument()
doc.setPlainText(sample.decode())
# Ask the same scanner as highlightBlock, with bracket colouring enabled.
styler = CodeStyler(doc, "GDScript", {"br0": "black"})
assert styler.tm is None
spans = []
state = -1
for line, text in enumerate(sample.decode().splitlines(), 1):
    runs, state = styler.scan(text, state)
    spans.extend([line, start, start + length, kind] for start, length, kind in runs)

reference = {"commit": sys.argv[1], "sha256": hashlib.sha256(sample).hexdigest(), "spans": spans}
(ROOT / "reference.json").write_text(json.dumps(reference) + "\n")
(ROOT / "src/keywords.json").write_text(json.dumps(LANGS["GDScript"][3].split()) + "\n")
print(len(spans), "spans from", type(styler).__module__, reference["commit"])
