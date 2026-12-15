"""Forge: unsaved work recovery."""
import json
import os
import time
from pathlib import Path

from .code_languages import STASH_LIMIT, UNSAVED
from .code_document import Doc


class RecoveryMixin:
    # ---------------------------------------------------------------- unsaved work, kept
    @staticmethod
    def _stash_file(path: str) -> Path:
        import hashlib
        return UNSAVED / (hashlib.sha1(path.encode("utf-8", "surrogateescape")).hexdigest()[:24] + ".json")

    def _stash_now(self) -> None:
        """Every changed document's text put by (and a saved one's taken away), so a quit, a crash or a power cut loses nothing."""
        if self._demo:
            return
        import hashlib
        for d in self._docs:
            if d.dirty and not d.binary and not d.read_only and len(d.text) <= STASH_LIMIT:
                if d.stashed is d.text:
                    continue
                try:
                    UNSAVED.mkdir(parents=True, exist_ok=True)
                    os.chmod(UNSAVED, 0o700)
                    f = self._stash_file(d.path)
                    if getattr(d, "saved_sha", (None,))[0] is not d.saved:
                        d.saved_sha = (d.saved, hashlib.sha1(d.saved.encode("utf-8", "surrogatepass")).hexdigest())
                    import huginn_store
                    huginn_store.write_json(f, {"path": d.path, "text": d.text, "base": d.saved_sha[1], "at": time.time()}, mode=0o600, ensure_ascii=True)
                    d.stashed = d.text
                except (OSError, ValueError):
                    pass
            elif d.stashed is not None:
                self._stash_drop(d)

    def _stash_drop(self, d: Doc) -> None:
        d.stashed = None
        try:
            self._stash_file(d.path).unlink(missing_ok=True)
        except OSError:
            pass

    def _stash_apply(self, d: Doc) -> None:
        """Opening a file whose unsaved changes were put by: they come back, as unsaved changes."""
        if self._demo:
            return
        f = self._stash_file(d.path)
        try:
            if not f.is_file():
                return
            data = json.loads(f.read_text(encoding="utf-8", errors="surrogatepass"))
            text, base = data["text"], str(data.get("base", ""))
            if data.get("path") != d.path or not isinstance(text, str) or len(text) > STASH_LIMIT:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            try:
                f.unlink(missing_ok=True)                     # not something Code wrote: it goes
            except OSError:
                pass
            return
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if d.binary or d.read_only:
            return
        if text == d.text:
            self._stash_drop(d)
            return
        import hashlib
        moved = base != hashlib.sha1(d.saved.encode("utf-8", "surrogatepass")).hexdigest()
        d.text = d.stashed = text
        if moved:
            d.mtime = -1.0                                    # the file changed on disk meanwhile: saving asks before replacing it
        self._brought.append((Path(d.path).name, moved))
        self._tell.start()

    def _tell_brought(self) -> None:
        got, self._brought = self._brought, []
        if not got:
            return
        what = f"your unsaved changes to {got[0][0]}" if len(got) == 1 else f"unsaved changes in {len(got)} files"
        also = " It has also changed on disk since: look before you save." if len(got) == 1 and got[0][1] else \
               " Some have also changed on disk since: look before you save." if any(m for _n, m in got) else ""
        self.said.emit(f"Brought back {what}.{also}", False)

    def _bring_back(self) -> None:
        """At the start, or when a folder opens: files with unsaved work put by that aren't open yet open again
        (this folder's, or any when no folder is open). Work put by more than a month ago is let go."""
        if self._demo:
            return
        try:
            files = sorted(UNSAVED.glob("*.json"))[:400]
        except OSError:
            return
        opened = 0
        for f in files:
            try:
                if time.time() - f.stat().st_mtime > 30 * 86400:
                    f.unlink(missing_ok=True)
                    continue
                path = json.loads(f.read_text(encoding="utf-8", errors="surrogatepass")).get("path")
            except (OSError, ValueError, AttributeError):
                continue
            if not isinstance(path, str) or any(d.path == path for d in self._docs) or not os.path.isfile(path):
                continue
            if self._root and not path.startswith(str(self._root) + os.sep):
                continue
            if opened < 12:
                opened += 1
                self.openFile(path, False)
