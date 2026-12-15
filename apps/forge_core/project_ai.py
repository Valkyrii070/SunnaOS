"""Project context, model conversations, review and application of proposed edits."""
import difflib
import re
import tempfile
import threading
import time
from pathlib import Path

import huginn_ai as hai
from huginn_code_ai import (
    DEMO_REPLIES, FIND_HITS, LOOKS, PROTOCOL, READ_LINES, REDACTION_EDIT_ERROR, REDACTION_MARKERS,
    SKIP_PARTS, cloud_messages, commands_in, counts, parse_answer, place, redact, secret
)
from .background import background
from .folders import files_in
from .loop import Event


class ProjectAIModel:
    """Code's side of it (`Backend.project`): the conversation the panel shows, and the changes waiting for you."""

    def _setup(self, loop, host):
        self.loop = loop
        self.host = host
        self._entries = []                            # [{kind: you | answer | look | sent | trouble | changes, …}]
        self._history = []                            # the conversation so far, for follow-ups
        self._live = ""                               # the reply being written
        self._busy = False
        self._stop = False
        self._props = []                              # the changes offered by the last answer, one per file
        self._turn = 0
        self._last_emit = 0.0
        self._review = None
        self._approved_target = None
        self._listed_sources = set()

    # ---------------------------------------------------------------- what the panel shows
    def _post(self, what, data):
        self.loop.post(lambda: self._heard(what, data))

    def _shown_live(self) -> str:
        if not self._busy or not self._live:
            return ""
        head = self._live.lstrip()[:5].upper()
        if head.startswith(("READ", "FIND", "LIST")):
            return ""
        said, _ = parse_answer(self._live)
        cut = said.find("<<<<<<<")
        return said[:cut] if cut >= 0 else said


    @property
    def entries(self):
        return self._entries

    @property
    def live(self):
        return self._shown_live()

    @property
    def busy(self):
        return self._busy

    @property
    def proposals(self):
        return [{k: v for k, v in p.items() if k not in ("blocks", "abs")} for p in self._props]

    @property
    def where(self):
        return self._where_label()

    @property
    def preview(self):
        return self._review[0] if self._review else ""

    @property
    def previewService(self):
        return self._review[1] if self._review else ""

    def _where_label(self) -> str:
        if getattr(self.host, "_demo", False):
            return "Sunna AI (a demonstration)"
        cfg = hai.load_config()
        prov = cfg.get("provider", "")
        if prov == "local":
            return "On this computer"
        info = hai.PROVIDERS.get(prov, {})
        model = cfg.get("models", {}).get(prov, "")
        return (info.get("label", "") + (" · " + model if model else "")) if info else ""

    # ---------------------------------------------------------------- the project, as the model may see it
    def _files(self) -> list:
        return [f for f in self.host._all_files() if not (set(f.split("/")) & SKIP_PARTS)]

    def _roots(self) -> list:
        return [Path(r).resolve() for r in (self.host._roots or ([self.host._root] if self.host._root else []))]

    def _resolve(self, rel: str):
        """A path the model gave, as a file inside the project (None if it's outside it, or in .git)."""
        rel = rel.strip().replace("\\", "/")
        if not rel:
            return None
        files = set(self.host._all_files())
        cand = rel[2:] if rel.startswith("./") else rel
        if cand in files:
            p = Path(self.host._abs(cand))
        else:
            p = Path(rel) if rel.startswith("/") else Path(self.host._abs(cand)) if self.host._root else None
        if p is None:
            return None
        try:
            real = p.resolve()
        except OSError:
            return None
        for root in self._roots():
            if real == root or root in real.parents:
                if set(real.relative_to(root).parts) & {".git"}:
                    return None
                return real
        return None

    def _rel(self, p: Path) -> str:
        return self.host._name_of(str(p)) if self.host._root else str(p)

    def _text_of(self, p: Path):
        """The file's text as it is now: an open tab's (unsaved changes and all), else what's on disk."""
        for d in self.host._docs:
            try:
                if Path(d.path).resolve() == p:
                    return d.text
            except OSError:
                continue
        try:
            data = p.read_bytes()[:2_000_000]
        except OSError:
            return None
        if b"\0" in data[:8192]:
            return None
        return data.decode("utf-8", "replace")

    def _look(self, verb: str, arg: str, budget: list, cloud=False, sources=None) -> str:
        """What one READ, FIND or LIST finds, within what's left of the budget (characters)."""
        if verb == "READ":
            m = re.match(r"^(.*?)(?:\s+(\d+)\s*-\s*(\d+))?$", arg)
            rel, a, b = m.group(1).strip(), m.group(2), m.group(3)
            p = self._resolve(rel)
            if secret(rel, p):
                return f"{rel}: left out (it may hold passwords or keys)."
            if p is None or not p.is_file():
                return f"{rel}: there's no such file in the project."
            text = self._text_of(p)
            if text is None:
                return f"{rel}: not text."
            lines = (redact(text) if cloud else text).split("\n")
            first = max(1, int(a)) if a else 1
            last = min(len(lines), int(b) if b else first + READ_LINES - 1, first + READ_LINES - 1)
            part = "\n".join(lines[first - 1:last])
            if len(part) > budget[0]:
                part = part[:max(0, budget[0])]
                last = first + part.count("\n")
            budget[0] -= len(part)
            more = f" (lines {first}-{last} of {len(lines)}; READ {rel} {last + 1}-{min(len(lines), last + READ_LINES)} for more)" if last < len(lines) else ""
            self._looked.add(self._rel(p))
            if sources is not None:
                sources.add(self._rel(p))
            return f"=== {self._rel(p)}{more}\n{part}"
        if verb == "FIND":
            if not arg:
                return "FIND needs some text."
            needle, hits, seen = arg.lower(), [], 0
            roots = self._roots()
            for rel in self._files():
                if secret(rel) or seen > 4000:
                    continue
                seen += 1
                try:
                    p = Path(self.host._abs(rel)).resolve()
                    if not any(p.is_relative_to(r) for r in roots) or secret(p):
                        continue
                    if p.stat().st_size > 1_000_000:
                        continue
                except (OSError, RuntimeError):
                    continue
                text = self._text_of(p)
                if not text or needle not in text.lower():
                    continue
                if cloud:
                    text = redact(text)
                for n, line in enumerate(text.split("\n"), 1):
                    if needle in line.lower():
                        hits.append(f"{rel}:{n}: {line.strip()[:160]}")
                        if sources is not None:
                            sources.add(rel)
                        if len(hits) >= FIND_HITS:
                            break
                if len(hits) >= FIND_HITS:
                    break
            out = "\n".join(hits) if hits else "(nothing)"
            budget[0] -= len(out)
            return f"=== FIND {arg}\n{out}"
        if verb == "LIST":
            folder = arg.strip("/").strip()
            pre = folder + "/" if folder and folder != "." else ""
            kids = sorted({f[len(pre):].split("/")[0] + ("/" if "/" in f[len(pre):] else "") for f in self._files() if f.startswith(pre)})
            out = "\n".join(kids[:300]) if kids else "(no such folder)"
            if sources is not None and kids:
                sources.add(pre or "./")
                sources.update(pre + kid for kid in kids[:300])
            budget[0] -= len(out)
            return f"=== LIST {folder or '.'}\n{out}"
        return f"{verb}: not something Forge can do."

    def _context(self, ctx: dict, budget: list, cloud=False) -> tuple:
        """What's said with the question: the project's files by name, the open file (all of a short one, else what's
    round the cursor, and what's selected), its problems, and the file and folder names it includes."""
        files = self._files()
        sent = []
        parts = [f"The project: {self.host._root.name if self.host._root else 'no folder open'}."]
        if files:
            shown = files if len(files) <= 400 else files[:400]
            parts.append("Its files:\n" + "\n".join(shown) + (f"\n… and {len(files) - 400} more (LIST a folder to see them)" if len(files) > 400 else ""))
            sent.append("the names of its files")
        i = int(ctx.get("tab", -1))
        if 0 <= i < len(self.host._docs):
            d = self.host._docs[i]
            rel = self._rel(Path(d.path)) if not d.path.startswith("untitled:") else Path(d.path).name
            text = redact(d.text) if cloud else d.text
            lines = text.split("\n")
            line = max(0, min(len(lines) - 1, int(ctx.get("line", 0))))
            sel = str(ctx.get("selected") or "")
            if secret(rel, None if d.path.startswith("untitled:") else d.path):
                parts.append(f"The file open in the editor is {rel} (left out: it may hold passwords or keys).")
            else:
                if len(text) <= min(budget[0] // 2, 30000):
                    body, what = text, f"The file open in the editor, {rel} (the cursor is on line {line + 1}):"
                else:
                    a, b = max(0, line - 80), min(len(lines), line + 80)
                    body, what = "\n".join(lines[a:b]), f"The file open in the editor is {rel}, {len(lines)} lines; lines {a + 1}-{b} (the cursor is on line {line + 1}):"
                budget[0] -= len(body)
                parts.append(f"{what}\n{body}")
                sent.append(rel)
                self._looked.add(rel)
                if sel.strip():
                    if cloud:
                        sel = "[selection omitted because the file contains a possible secret]" if text != d.text else redact(sel)
                    parts.append(f"Selected in it:\n{sel[:8000]}")
                probs = [p for p in d.problems if p.get("severity", 1) <= 2][:10]
                if probs:
                    parts.append("Problems Forge found in it:\n" + "\n".join(f"line {p['line'] + 1}: {p['message']}" for p in probs))
        sources = set(files[:400]) | self._looked
        if self.host._root:
            sources.add(self.host._root.name + "/")
        return "\n\n".join(parts), sent, sources

    # ---------------------------------------------------------------- asking
    def ask_async(self, question, ctx):
        """Enumerate files off-loop before creating the context from live tabs."""
        roots = list(self.host._root_names().items())
        hidden = list(self.host._hide)
        root = self.host._root
        turn = self._turn

        def collect():
            return {folder: files_in(folder, hidden) for _, folder in roots}

        def ready(files):
            if turn != self._turn or root != self.host._root or roots != list(self.host._root_names().items()) or hidden != self.host._hide:
                return
            if isinstance(files, Exception):
                self._entries.append({"kind": "trouble", "text": "Could not list project files."})
                self.changed.emit()
                return
            self.host._files_cache = files.get(root, [])
            if len(roots) > 1:
                self.host._space_cache = [f"{name}/{path}" for name, folder in roots for path in files[folder]]
            self.ask(question, ctx)

        background(self.loop, collect, ready)

    def ask(self, question: str, ctx) -> None:
        question = (question or "").strip()
        if not question or self._busy:
            return
        ctx = dict(ctx or {})
        if not getattr(self.host, "_demo", False) and not hai.ready("code"):
            self._entries = self._entries + [{"kind": "you", "text": question}, {"kind": "trouble", "text": "Sunna AI is off for Forge. Turn it on in Settings › AI."}]
            self.changed.emit()
            return
        self._entries = self._entries + [{"kind": "you", "text": question}]
        self._busy, self._stop, self._live = True, False, ""
        self._turn += 1
        self._looked = set()
        cfg = hai.load_config()
        local = hai.on_this_computer(cfg)
        target = hai.cloud_target(cfg)
        if local or self._approved_target != target:
            self._approved_target = None
            self._listed_sources = set()
        budget = [20_000 if cfg.get("provider") == "local" else 160_000]
        context, sent, sources = self._context(ctx, budget, not local and not getattr(self.host, "_demo", False))
        listed = self._listed_sources
        approved = self._approved_target == target
        self.changed.emit()
        turn = self._turn

        def work():
            try:
                self._converse(question, context, sent, budget, cfg, turn, target, approved, listed, sources)
            except hai.Failed as err:
                self._post("trouble", (turn, redact(str(err))))
            except Exception:                               # noqa: BLE001  (don't include request data in errors)
                self._post("trouble", (turn, "Something went wrong while asking Sunna AI."))
        threading.Thread(target=work, daemon=True).start()

    def _chat(self, cfg, messages, on_text) -> str:
        if getattr(self.host, "_demo", False):
            reply = DEMO_REPLIES[min(len([m for m in messages if m["role"] == "assistant"]) % 2, 1)]
            for k in range(0, len(reply), 24):
                if self._stop:
                    break
                time.sleep(0.02)
                on_text(reply[k:k + 24])
            return reply
        prov, model = hai.model_for(cfg)                      # (a model on this computer has a 16,000-token window for all of it)
        return hai.chat(prov, model, messages, on_text, lambda: self._stop, cfg, max_tokens=4096 if prov == "local" else 8192)

    def _converse(self, question, context, sent, budget, cfg, turn, target, approved, listed, sources) -> None:
        system = hai.SYSTEM + "\n\n" + PROTOCOL
        first = f"{context}\n\nThe question: {question}"
        msgs = [{"role": "system", "content": system}] + self._history[-6:] + [{"role": "user", "content": first}]
        reply = ""
        provider = cfg.get("provider", "")
        cloud = not getattr(self.host, "_demo", False) and not hai.on_this_computer(cfg)
        if cloud and not approved:
            _, preview = cloud_messages(msgs)
            answer = threading.Event()
            allowed = []
            label = hai.PROVIDERS.get(provider, {}).get("label", provider)
            self._post("preview", (turn, (preview, label, answer, allowed, target)))
            while not answer.wait(0.1) and not self._stop and turn == self._turn:
                pass
            if not allowed or self._stop or turn != self._turn:
                self._post("trouble", (turn, "Request cancelled."))
                return
            listed.update(sources)
        for rnd in range(LOOKS + 2):
            if self._stop or turn != self._turn:
                return
            if cloud:
                added = sources - listed
                if added:
                    self._post("sources", (turn, "Also sending to the model: " + redact(", ".join(sorted(added)))))
                    listed.update(added)
                msgs, _ = cloud_messages(msgs, preview=False)
            self._post("live", (turn, None))
            reply = self._chat(cfg, msgs, lambda piece: self._post("live", (turn, piece)))
            if self._stop or turn != self._turn:
                self._post("trouble", (turn, "Stopped."))
                return
            looks = commands_in(reply)
            if not looks or rnd == LOOKS + 1:
                break
            if rnd == LOOKS:                                  # (still looking: it's asked to answer with what it has)
                msgs += [{"role": "assistant", "content": reply}, {"role": "user", "content": "That's all the looking there's room for: answer now, with what you've seen."}]
                continue
            found = []
            sources = set()
            for verb, arg in looks[:8]:
                self._post("look", (turn, f"{verb.title()} {arg}".strip()))
                found.append(self._look(verb, arg, budget, cloud, sources) if budget[0] > 0 else f"{verb} {arg}: no room left to look further; answer with what you have.")
            msgs += [{"role": "assistant", "content": reply}, {"role": "user", "content": "\n\n".join(found)}]
        said, edits = parse_answer(reply)
        self._history = (self._history + [{"role": "user", "content": f"(About {', '.join(sent[1:]) or 'the project'}) {question}"},
                                          {"role": "assistant", "content": reply}])[-6:]
        self._post("answer", (turn, {"said": said, "edits": edits, "looked": sorted(self._looked), "sent": sent,
                                         "cloud": cloud, "provider": provider}))

    def stop(self) -> None:
        self._stop = True
        self.review(False)

    def review(self, yes: bool) -> None:
        if self._review:
            _, _, answer, allowed, target = self._review
            self._review = None
            if yes and not self._stop:
                self._approved_target = target
                allowed.append(True)
            answer.set()
            self.changed.emit()

    def codeExcerpt(self, path: str, source: str, excerpt: str) -> str:
        if secret(path):
            return "[file omitted because it may contain passwords or keys]"
        if redact(source) != source and source != excerpt:
            return "[selection omitted because the file contains a possible secret]"
        return redact(excerpt)

    def checkRedactionEdit(self, before: str, after: str) -> str:
        if any(after.count(marker) > before.count(marker) for marker in REDACTION_MARKERS):
            return REDACTION_EDIT_ERROR
        return ""

    def clear(self) -> None:
        """A new conversation (what's offered and not yet put in goes too)."""
        self.stop()
        self._turn += 1
        self._approved_target = None
        self._listed_sources = set()
        self._busy, self._live, self._entries, self._history, self._props = False, "", [], [], []
        self.changed.emit()

    def _heard(self, what: str, data) -> None:
        turn, payload = data
        if turn != self._turn:
            return                                            # (an old conversation's, after Clear)
        if what == "preview":
            if not self._stop:
                self._review = payload
                self.changed.emit()
            return
        if what == "live":
            self._live = "" if payload is None else self._live + payload
            now = time.monotonic()
            if payload is None or now - self._last_emit > 0.08:     # (the panel is told a dozen times a second, not per word)
                self._last_emit = now
                self.changed.emit()
            return
        if what == "look":
            self._entries = self._entries + [{"kind": "look", "text": payload}]
        elif what == "sources":
            self._entries = self._entries + [{"kind": "sent", "text": payload}]
        elif what == "trouble":
            self._busy, self._live = False, ""
            self._entries = self._entries + [{"kind": "trouble", "text": payload}]
        elif what == "answer":
            self._busy, self._live = False, ""
            self._entries = self._entries + [{"kind": "answer", "text": payload["said"] or ("Here are the changes." if payload["edits"] else "")}]
            self._offer(payload["edits"])
            where = self._where_label()
            looked = payload["looked"]
            if getattr(self.host, "_demo", False) or payload["provider"] == "local":
                note = "Nothing left this computer." if not getattr(self.host, "_demo", False) else ""
            else:
                note = f"Sent to {where.split(' · ')[0]}: your question, " + ", ".join(payload["sent"][:1] + [f for f in looked]) + "."
                if not payload["cloud"]:
                    note += " The service is on this computer."
            if note:
                self._entries = self._entries + [{"kind": "sent", "text": note}]
            if self._props:
                self._entries = self._entries + [{"kind": "changes", "count": len(self._props)}]
        self.changed.emit()

    # ---------------------------------------------------------------- the changes offered, and putting them in
    def _offer(self, edits: list) -> None:
        by_file, order, refused = {}, [], []
        for path, search, replace in edits:
            p = self._resolve(path) if path else None
            if p is None or secret(path, p):
                refused.append(path or "(no file named)")
                continue
            key = str(p)
            if key not in by_file:
                by_file[key] = {"abs": p, "rel": self._rel(p), "blocks": []}
                order.append(key)
            by_file[key]["blocks"].append((search, replace))
        props = []
        for key in order:
            f = by_file[key]
            now = self._text_of(f["abs"]) if f["abs"].exists() else None
            new, placed, missed = self._after(now, f["blocks"])
            added, removed = counts(now or "", new) if new is not None else (0, 0)
            props.append({"rel": f["rel"], "abs": f["abs"], "blocks": f["blocks"], "isNew": now is None, "added": added, "removed": removed,
                          "placed": placed, "missed": missed, "state": "waiting" if placed else "failed",
                          "why": "" if placed else "Its changes don't match the file as it is: see them, and put them in by hand."})
        for path in refused:
            props.append({"rel": path, "abs": None, "blocks": [], "isNew": False, "added": 0, "removed": 0, "placed": 0, "missed": 0,
                          "state": "failed", "why": "Outside the project, in .git, or a file that may hold secrets: Forge won't change it."})
        self._props = props

    def _after(self, text, blocks) -> tuple:
        """(the file's text with the blocks put in, how many went in, how many didn't): None when none did."""
        if text is None:                                      # a new file: what its block says
            body = next((r for s, r in blocks if not s.strip()), None)
            return (body if body is None or body.endswith("\n") else body + "\n"), (1 if body is not None else 0), (0 if body is not None else len(blocks))
        placed = missed = 0
        for search, replace in blocks:
            got = place(text, search, replace)
            if got is None:
                missed += 1
            else:
                text, placed = got, placed + 1
        return (text if placed else None), placed, missed

    def reviewRows(self, k: int) -> list:
        """The change to one file, as Code's diff view shows a diff (the file as it is now, against it changed)."""
        if not 0 <= k < len(self._props):
            return []
        p = self._props[k]
        from .git_data import diff_rows
        if p["abs"] is None:
            return [{"kind": "hunk", "old": "", "new": "", "text": p["why"]}]
        now = self._text_of(p["abs"]) if p["abs"].exists() else ""
        new, placed, missed = self._after(now if p["abs"].exists() else None, p["blocks"])
        if new is None:                                       # nothing places: show what it wanted, to copy from
            rows = [{"kind": "hunk", "old": "", "new": "", "text": p["why"]}]
            for s, r in p["blocks"]:
                rows += [{"kind": "del", "old": "", "new": "", "text": x} for x in s.split("\n")] + [{"kind": "add", "old": "", "new": "", "text": x} for x in r.split("\n")]
                rows.append({"kind": "hunk", "old": "", "new": "", "text": ""})
            return rows
        diff = "".join(difflib.unified_diff(now.splitlines(True), new.splitlines(True), "a/" + p["rel"], "b/" + p["rel"], n=3))
        rows = diff_rows(diff)
        if missed:
            rows.insert(0, {"kind": "hunk", "old": "", "new": "", "text": f"{missed} of its changes don't match the file as it is now, and are left out."})
        return rows

    def apply(self, k: int) -> str:
        """Put one file's changes in: as unsaved changes in its tab (opened if it isn't), one step of its Undo; a new
    file is made. Placed in the file as it is now. -> "" or why not."""
        if not 0 <= k < len(self._props):
            return "That change has gone."
        p = self._props[k]
        if p["state"] != "waiting" or p["abs"] is None:
            return p.get("why") or "Already done."
        target = p["abs"]
        if p["isNew"]:
            if target.exists():
                return f"{p['rel']} is there now: look at it before making it again."
            body, placed, _ = self._after(None, p["blocks"])
            if body is None:
                return "Its changes don't provide text for the new file."
            why = self.checkRedactionEdit("", body)
            if why:
                return why
            try:
                import huginn_store

                with tempfile.TemporaryDirectory(prefix="forge-ai-") as scratch:
                    source = Path(scratch) / "new"
                    huginn_store.write_text(source, body)
                    huginn_store.copy_file(source, target, overwrite=False, verify=False)
            except FileExistsError:
                return f"{p['rel']} is there now: look at it before making it again."
            except OSError as err:
                return f"Couldn't make {p['rel']} ({err.strerror or err})."
            self.host.openFile(str(target), False)
        else:
            idx = self._tab_of(target)
            if idx < 0:
                self.host.openFile(str(target), False)
                idx = self._tab_of(target)
            if idx < 0:
                return f"Couldn't open {p['rel']}."
            d = self.host._docs[idx]
            if d.read_only:
                return f"{p['rel']} can't be changed here ({d.why or 'read-only'})."
            new, placed, missed = self._after(d.text, p["blocks"])
            if new is None:
                p["state"], p["why"] = "failed", "Its changes don't match the file as it is now."
                self.changed.emit()
                return p["why"]
            why = self.checkRedactionEdit(d.text, new)
            if why:
                return why
            at, was, seg = self.host._span(d.text, new)
            self.host._edit_text(idx, [[at, at + len(was), seg]])
            p["missed"] = missed
        p["state"] = "applied"
        self.changed.emit()
        return ""

    def _tab_of(self, target: Path) -> int:
        for i, d in enumerate(self.host._docs):
            try:
                if Path(d.path).resolve() == target:
                    return i
            except OSError:
                continue
        return -1

    def discard(self, k: int) -> None:
        if 0 <= k < len(self._props) and self._props[k]["state"] == "waiting":
            self._props[k]["state"] = "left"
            self.changed.emit()

    def applyAll(self) -> str:
        """Every file still waiting. -> what happened, in words."""
        done, failed = 0, []
        for k, p in enumerate(self._props):
            if p["state"] == "waiting":
                why = self.apply(k)
                if why:
                    failed.append(p["rel"])
                else:
                    done += 1
        if not done and not failed:
            return "Nothing is waiting."
        said = f"Put in {done} file{'s' if done != 1 else ''} as unsaved changes: look them over, then save." if done else ""
        if failed:
            said += (" " if said else "") + f"Not put in: {', '.join(failed)}."
        return said


class ProjectAI(ProjectAIModel):
    def __init__(self, loop, host):
        self.changed = Event()
        self._setup(loop, host)
