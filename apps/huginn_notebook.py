"""Notebooks (.ipynb) in Code.

A notebook is cells: Python to run, and text (Markdown) between. The file is Jupyter's own format (nbformat 4), read
and written so Jupyter, VS Code and GitHub open what Code saved and Code opens theirs: cell ids, outputs, execution
counts and the metadata Code doesn't use are all kept.

Code runs the cells itself with huginn_nb_kernel.py: a plain Python (the project's .venv when it has one), no Jupyter
and no ipykernel needed. That is also the limit: IPython's % magics and ! shell lines aren't Python, and say so.

parse() and dump() are plain functions; Kernel is the running Python behind one notebook.
"""
from __future__ import annotations

import json
import re
import uuid

from forge_core import kernel

KERNEL = kernel.KERNEL
python_for = kernel.python_for
KINDS = ("code", "markdown", "raw")
MAX_TEXT = 400_000                    # the text kept under one cell (the oldest goes first)
MAX_OUTPUTS = 200                     # separate outputs kept under one cell
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _text(value) -> str:
    """nbformat writes text as a string or as a list of lines."""
    if isinstance(value, list):
        return "".join(str(v) for v in value)
    return value if isinstance(value, str) else ""


def _lines(text: str):
    """Text as nbformat writes it: a list of lines, each keeping its line end."""
    return text.splitlines(True)


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def new_cell(kind: str = "code", source: str = "") -> dict:
    return {"id": new_id(), "kind": kind if kind in KINDS else "code", "source": source, "outputs": [], "count": None, "meta": {}, "more": {}}


def parse(text: str) -> dict:
    """A notebook file's text as {cells: [{id, kind, source, outputs (nbformat's own), count, meta, more}], meta,
    minor, more}. A ValueError says why it isn't a notebook Code can read. An empty file is an empty notebook."""
    if not text.strip():
        return {"cells": [new_cell()], "meta": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python"}}, "minor": 5, "more": {}}
    try:
        raw = json.loads(text)
    except ValueError as err:
        raise ValueError(f"This isn't a notebook: its JSON couldn't be read ({err}).") from err
    if not isinstance(raw, dict) or not isinstance(raw.get("cells"), list):
        if isinstance(raw, dict) and isinstance(raw.get("worksheets"), list):
            raise ValueError("This notebook is in the old format (before 2015). Jupyter can convert it: jupyter nbconvert --to notebook.")
        raise ValueError("This isn't a notebook: it has no cells.")
    if raw.get("nbformat") not in (4, None):
        raise ValueError(f"This notebook is format {raw.get('nbformat')}, and Forge reads format 4.")
    cells, seen = [], set()
    for c in raw["cells"]:
        if not isinstance(c, dict):
            continue
        kind = c.get("cell_type") if c.get("cell_type") in KINDS else "raw"
        ident = c.get("id") if isinstance(c.get("id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", c["id"]) and c["id"] not in seen else new_id()
        seen.add(ident)
        cells.append({"id": ident, "kind": kind, "source": _text(c.get("source")),
                      "outputs": [o for o in c.get("outputs") if isinstance(o, dict)] if kind == "code" and isinstance(c.get("outputs"), list) else [],
                      "count": c.get("execution_count") if isinstance(c.get("execution_count"), int) else None,
                      "meta": c.get("metadata") if isinstance(c.get("metadata"), dict) else {},
                      "more": {k: v for k, v in c.items() if k not in ("id", "cell_type", "source", "outputs", "execution_count", "metadata")}})
    return {"cells": cells, "meta": raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
            "minor": raw.get("nbformat_minor") if isinstance(raw.get("nbformat_minor"), int) else 5,
            "more": {k: v for k, v in raw.items() if k not in ("cells", "metadata", "nbformat", "nbformat_minor")}}


def dump(nb: dict) -> str:
    """The notebook as Jupyter writes it (one space of indent, keys in order, a last newline)."""
    cells = []
    for c in nb["cells"]:
        row = dict(c.get("more") or {}, cell_type=c["kind"], id=c["id"], metadata=c.get("meta") or {}, source=_lines(c["source"]))
        if c["kind"] == "code":
            row.update(execution_count=c.get("count"), outputs=c.get("outputs") or [])
        cells.append(row)
    out = dict(nb.get("more") or {}, cells=cells, metadata=nb.get("meta") or {}, nbformat=4, nbformat_minor=max(5, int(nb.get("minor") or 5)))
    return json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def plain(text: str) -> str:
    """Terminal colours taken out (tracebacks from IPython carry them)."""
    return _ANSI.sub("", text)


def shown(outputs: list) -> list:
    """A cell's outputs as what the window draws: [{kind: "text"|"error"|"image"|"html"|"markdown", text, src}]."""
    rows = []
    for o in outputs:
        kind = o.get("output_type")
        if kind == "stream":
            text = plain(_text(o.get("text")))
            if rows and rows[-1]["kind"] == ("error" if o.get("name") == "stderr" else "text") and rows[-1].get("stream"):
                rows[-1]["text"] += text
            else:
                rows.append({"kind": "error" if o.get("name") == "stderr" else "text", "text": text, "src": "", "stream": True})
        elif kind == "error":
            tb = o.get("traceback") if isinstance(o.get("traceback"), list) else []
            rows.append({"kind": "error", "text": plain("\n".join(str(t) for t in tb)) or f"{o.get('ename', 'Error')}: {o.get('evalue', '')}", "src": ""})
        elif kind in ("execute_result", "display_data"):
            data = o.get("data") if isinstance(o.get("data"), dict) else {}
            if isinstance(data.get("image/png"), (str, list)) or isinstance(data.get("image/jpeg"), (str, list)):
                mime = "image/png" if "image/png" in data else "image/jpeg"
                rows.append({"kind": "image", "text": "", "src": f"data:{mime};base64," + _text(data[mime]).replace("\n", "")})
            elif "image/svg+xml" in data:
                import base64
                rows.append({"kind": "image", "text": "", "src": "data:image/svg+xml;base64," + base64.b64encode(_text(data["image/svg+xml"]).encode()).decode("ascii")})
            elif "text/markdown" in data:
                rows.append({"kind": "markdown", "text": _text(data["text/markdown"]), "src": ""})
            elif "text/html" in data and "<script" not in _text(data["text/html"]).lower():
                rows.append({"kind": "html", "text": _text(data["text/html"]), "src": ""})
            elif "text/plain" in data:
                rows.append({"kind": "text", "text": _text(data["text/plain"]), "src": ""})
    for r in rows:
        if r.pop("stream", None) and r["text"].endswith("\n"):
            r["text"] = r["text"][:-1]                              # (print's own last line end isn't an empty line to show)
        if len(r["text"]) > MAX_TEXT:
            r["text"] = "… (the start of this output isn't shown)\n" + r["text"][-MAX_TEXT:]
    return rows


def add_output(cell: dict, msg: dict) -> None:
    """Put what the kernel said under the cell, as nbformat keeps it."""
    outs, kind = cell["outputs"], msg.get("type")
    if kind == "stream":
        name, text = ("stderr" if msg.get("name") == "stderr" else "stdout"), str(msg.get("text", ""))
        if outs and outs[-1].get("output_type") == "stream" and outs[-1].get("name") == name:
            joined = _text(outs[-1].get("text")) + text
            outs[-1]["text"] = _lines(joined[-MAX_TEXT:])
        else:
            outs.append({"output_type": "stream", "name": name, "text": _lines(text[-MAX_TEXT:])})
    elif kind in ("result", "display"):
        data = {k: (_lines(v) if k.startswith("text/") or k == "image/svg+xml" else v) for k, v in (msg.get("data") or {}).items() if isinstance(v, str)}
        row = {"output_type": "execute_result" if kind == "result" else "display_data", "data": data, "metadata": {}}
        if kind == "result":
            row["execution_count"] = msg.get("count")
        outs.append(row)
    elif kind == "error":
        outs.append({"output_type": "error", "ename": str(msg.get("ename", "Error")), "evalue": str(msg.get("evalue", "")), "traceback": [str(t) for t in msg.get("traceback") or []]})
    if len(outs) > MAX_OUTPUTS:
        del outs[:len(outs) - MAX_OUTPUTS]


def not_python(source: str) -> str:
    """IPython's own lines, which a plain Python can't run: said before the cell is tried ("" when there are none)."""
    for line in source.splitlines():
        s = line.lstrip()
        if s.startswith("%%") or (s.startswith("%") and re.match(r"%[A-Za-z_]", s)):
            return f"“{s.split()[0]}” is an IPython magic, not Python. Forge runs plain Python: take the line out, or do the same in Python."
        if s.startswith("!") and len(s) > 1:
            return "A line starting with ! is IPython's way to run a shell command. In plain Python: import subprocess; subprocess.run([...])"
    return ""


# Reading and writing notebooks must also work on a system without Qt.
try:
    from PySide6.QtCore import QObject, Signal
except ModuleNotFoundError as error:
    if error.name not in ("PySide6", "PySide6.QtCore"):
        raise
else:
    from forge_qml.qt_loop import QtLoop

    class Kernel(kernel.KernelSession, QObject):
        said = Signal(dict)
        idle = Signal()
        gone = Signal(str)

        def __init__(self, folder: str, python: str = "", parent=None):
            super().__init__(parent)
            self._setup(QtLoop(self), folder, python)

        def _make_process(self):
            proc = super()._make_process()
            self.destroyed.connect(proc.dispose)
            return proc
