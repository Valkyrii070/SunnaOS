"""Notebook cells share the workspace document and one kernel per open path."""
from pathlib import Path

import huginn_notebook as nbk
from .kernel import Kernel
from .loop import Event
from .timer import Timer

FLUSH_MS = 400
REDRAW_MS = 60  # Batch a fast cell's output so it cannot redraw once per line.


class Notebooks:
    def _init_notebooks(self):
        self._kernels = {}
        self._nb_dirty_tabs = set()
        self._nb_later = Timer(self.loop, FLUSH_MS, self._nb_flush_all)
        self._nb_tell = Timer(self.loop, REDRAW_MS, self._nb_told)
        self.nbChanged = Event()
        self.closing.connect(self._nb_flush_all)
        self.notebookClosed.connect(self._nb_end)

    def make_kernel(self, folder):
        return Kernel(self.loop, folder)

    def release_kernel(self, kernel):
        # The headless kernel needs no frontend cleanup after stop.
        pass

    def notebook_edit(self, index, text):
        self._edit_text(index, [[0, len(self._docs[index].text), text]])

    def _nb(self, i: int) -> tuple:
        """(the document, its cells) for a notebook tab; the cells are None when the text isn't a notebook."""
        if not 0 <= i < len(self._docs) or not self._docs[i].path.lower().endswith(".ipynb"):
            return None, None
        d = self._docs[i]
        if getattr(d, "nb_stale", False) or (getattr(d, "nb", None) is not None and getattr(d, "nb_text", None) == d.text):
            return d, d.nb
        try:
            d.nb, d.nb_why = nbk.parse(d.text), ""
        except ValueError as err:
            d.nb, d.nb_why = None, str(err)
        d.nb_text, d.nb_stale = d.text, False
        return d, d.nb

    def _nb_flush(self, d) -> None:
        """Write the cells into the document's text, if they have changed since."""
        if getattr(d, "nb_stale", False) and getattr(d, "nb", None) is not None and d in self._docs:
            d.nb_stale = False
            text = nbk.dump(d.nb)
            d.nb_text = text
            self.notebook_edit(self._docs.index(d), text)
            d.nb_text = d.text

    def _nb_flush_all(self) -> None:
        for d in list(self._docs):
            self._nb_flush(d)

    def _nb_touch(self, d, tell: bool = True) -> None:
        d.nb_stale = True
        self._nb_later.start()
        if tell:
            self._nb_dirty_tabs.add(d.path)
            self._nb_tell.start()

    def _nb_told(self) -> None:
        paths, self._nb_dirty_tabs = self._nb_dirty_tabs, set()
        for i, d in enumerate(self._docs):
            if d.path in paths:
                self.nbChanged.emit(i)

    def _nb_end(self, path: str) -> None:
        k = self._kernels.pop(path, None)
        if k is not None:
            k.stop()
            self.release_kernel(k)

    def _nb_quit(self) -> None:
        self._nb_flush_all()
        for path in list(self._kernels):
            self._nb_end(path)

    def _nb_cell(self, d, cell_id: str):
        return next((c for c in d.nb["cells"] if c["id"] == cell_id), None) if getattr(d, "nb", None) else None

    def notebook(self, i: int) -> dict:
        """What the window draws for a notebook tab."""
        d, nb = self._nb(i)
        if d is None:
            return {"ok": False, "why": "", "cells": []}
        if nb is None:
            return {"ok": False, "why": d.nb_why, "cells": []}
        k = self._kernels.get(d.path)
        running, queued = (k.running, k.queued) if k else ("", [])
        return {"ok": True, "why": "", "busy": bool(running), "alive": bool(k and k.alive), "python": (k.about.get("python", "") if k else ""),
                "cells": [{"id": c["id"], "kind": c["kind"], "source": c["source"], "count": c["count"] or 0, "outputs": nbk.shown(c["outputs"]),
                           "state": "running" if c["id"] == running else "queued" if c["id"] in queued else ""} for c in nb["cells"]]}

    def nbFlush(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._nb_flush(self._docs[i])

    def nbSetSource(self, i: int, cell_id: str, text: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and c["source"] != text:
            c["source"] = text.replace("\r\n", "\n").replace("\r", "\n")
            self._nb_touch(d, tell=False)                          # (the window already shows what was typed)

    def nbAdd(self, i: int, at: int, kind: str) -> str:
        """A new cell at a place (past the end: last). Returns its id."""
        d, nb = self._nb(i)
        if not nb or d.read_only:
            return ""
        c = nbk.new_cell(kind)
        nb["cells"].insert(max(0, min(at, len(nb["cells"]))), c)
        self._nb_touch(d)
        return c["id"]

    def nbRemove(self, i: int, cell_id: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and not d.read_only:
            nb["cells"].remove(c)
            if not nb["cells"]:
                nb["cells"].append(nbk.new_cell())
            self._nb_touch(d)

    def nbMove(self, i: int, cell_id: str, by: int) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and not d.read_only:
            at = nb["cells"].index(c)
            to = max(0, min(len(nb["cells"]) - 1, at + by))
            if to != at:
                nb["cells"].insert(to, nb["cells"].pop(at))
                self._nb_touch(d)

    def nbKind(self, i: int, cell_id: str, kind: str) -> None:
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is not None and kind in nbk.KINDS and c["kind"] != kind and not d.read_only:
            c.update(kind=kind, outputs=[], count=None)
            self._nb_touch(d)

    def _nb_kernel(self, d):
        k = self._kernels.get(d.path)
        if k is None:
            folder = str(Path(d.path).parent) if not d.path.startswith("untitled:") else str(self._root or Path.home())
            k = self._kernels[d.path] = self.make_kernel(folder)
            k.said.connect(lambda msg, path=d.path: self._nb_said(path, msg))
            k.idle.connect(lambda path=d.path: self._nb_dirty_tabs.add(path) or self._nb_tell.start())
            k.gone.connect(lambda why, path=d.path: (self._nb_dirty_tabs.add(path), self._nb_tell.start(), self.said.emit(why, True) if why and "couldn't be started" in why else None))
        return k

    def _nb_said(self, path: str, msg: dict) -> None:
        d = next((x for x in self._docs if x.path == path), None)
        c = self._nb_cell(d, str(msg.get("id", ""))) if d is not None else None
        if c is None:
            return
        if msg.get("type") == "done":
            if msg.get("count"):
                c["count"] = msg["count"]
        else:
            nbk.add_output(c, msg)
        self._nb_touch(d)

    def nbRun(self, i: int, cell_id: str) -> None:
        """Run a cell: its old output goes, and what it prints, its last line's value and its figures come under it."""
        d, nb = self._nb(i)
        c = self._nb_cell(d, cell_id) if nb else None
        if c is None or c["kind"] != "code" or self._demo:
            return
        k = self._nb_kernel(d)
        if c["id"] == k.running or c["id"] in k.queued:
            return
        c["outputs"], c["count"] = [], None
        why = nbk.not_python(c["source"])
        if why:
            nbk.add_output(c, {"type": "error", "ename": "NotPython", "evalue": why, "traceback": [why]})
        elif c["source"].strip():
            k.run(c["id"], c["source"])
        self._nb_touch(d)

    def nbRunAll(self, i: int) -> None:
        d, nb = self._nb(i)
        for c in (nb["cells"] if nb else []):
            if c["kind"] == "code":
                self.nbRun(i, c["id"])

    def nbInterrupt(self, i: int) -> None:
        d, _nb = self._nb(i)
        if d is not None and d.path in self._kernels:
            self._kernels[d.path].interrupt()
            self._nb_touch(d)

    def nbRestart(self, i: int) -> None:
        """End the notebook's Python: every name is forgotten; the outputs stay until cells are run again."""
        d, _nb = self._nb(i)
        if d is not None:
            self._nb_end(d.path)
            self._nb_dirty_tabs.add(d.path)
            self._nb_tell.start()

    def nbClear(self, i: int) -> None:
        d, nb = self._nb(i)
        if nb and not d.read_only:
            for c in nb["cells"]:
                c["outputs"], c["count"] = [], None
            self._nb_touch(d)
