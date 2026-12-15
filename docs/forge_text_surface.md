# Forge: the text-surface contract (core split, step 4)

Status: written by the ARCHITECT on 2026-12-15, for step 4 of `docs/forge_core_plan.md`. It refines plan §4. Codex implements it; Claude reviews.

## In plain English

When you type in Forge, the letters live in the editor box on screen. Forge's thinking part keeps its own copy, so it can save the file, ask Godot for suggestions and move breakpoints when lines move. Today that copy is tied to Qt's own text box. This step unties it.
- The screen's editor keeps the real text and the Undo history.
- The core keeps a numbered copy, and every change the editor makes is reported to it.
- When the core wants to change the text (a rename, a format, Replace All), it asks the editor to do it, quoting the copy's number. If you typed in the meantime, the number is out of date and the editor says no, so your typing is never overwritten.
- A save first makes sure every change you typed has reached the copy.

The same rules will let the future GTK window use CodeMirror, without changing the core.

---

## 1. Who owns what

| Thing | Owner while a tab is open | Owner while no editor shows the file |
|---|---|---|
| The text | The text surface (QTextDocument now, CodeMirror later) | `Document.text` in the core |
| Undo and redo | The text surface | — |
| The core's copy and its version | `Document` (`text`, `version`) | `Document` |
| Line breaks inside | Always `\n`. `crlf`, `bom`, `encoding` and `wide` are file facts the core restores on save | same |
| Breakpoint lines, semantic colours, diagnostics | The core, shifted from the reported changes, as `_took` does today | the core |

**One rule:** while a surface is attached, the core never changes `Document.text` by itself. Every core edit goes through `apply_edits`, comes back as an ordinary change report, and only then updates the copy. Then there is only one order of events, so there is nothing to merge.

## 2. Units

- **On the wire, offsets are UTF-16 code units.** That's how Qt, CodeMirror and LSP all count.
- `Document` converts to Python string indices only where it slices its own text, with the helpers now in `huginn_code_more` (`u16`, `from16`). Move them to `forge_core/text_units.py` and leave the old names re-exported.
- `Document` caches whether its text has any character above U+FFFF (`astral`). When it has none, the two units are the same and no conversion runs. That keeps typing cheap.
- Lines and columns: lines count from 0, and columns are UTF-16 units from the line's start, as LSP does.

## 3. `forge_core/document.py`

`Document` is today's `FileContent` (load, decoding, read-only, cut long lines, guard and claim fields), without `qdoc`, `qdoc_owner`, `unsynced` or `on_change`. It keeps the public attribute names that tests and callers read (`text`, `saved`, `version`, `dirty`, `path`, `lang` and the rest), so `code_names_test` and the existing suites keep passing. Add:

```python
class Document:
    version: int                       # +1 for every change applied, from any source
    def apply_changes(self, base_version: int, changes: list[tuple[int, int, str]]) -> bool:
        """changes: (from16, to16, insert), in one batch, as the surface made them, each against the text left by the one before.
        False, and nothing applied, when base_version != self.version: the caller resynchronises (section 5)."""
    def line_col(self, at16: int) -> tuple[int, int]: ...
    def offset(self, line: int, col16: int) -> int: ...      # a column past the line's end stops at the line's end
    def line_span(self, at16: int) -> tuple[int, int]: ...   # [start, end) of that line, the end before its "\n"
    changed: Event                                         # (doc, version, changes): after the copy has moved
```

- Keep a list of line starts, updated from each change (bisect for lookups). Don't rebuild it from the whole text on each key.
- `lineColOf`, `posOf` and `lineSpan` in the Qt façade then answer from `Document` and no longer ask Qt. Their results must stay the same, including the clamping at the ends that today's code does. Test that against the current behaviour.
- The shifting of breakpoints and semantic colours, the lint, live-marks and stash timers, auto-save, and claiming a guarded file all hang off `changed`, as `_took` does them now.

## 4. `forge_core/editor_api.py`: `TextSurface`

What the core asks of a surface:

```python
class TextSurface(Protocol):
    def attach(self, doc_id: str, text: str, version: int) -> None
        # show this text; from now on report changes against `version`
    def detach(self, doc_id: str) -> None
    def set_text(self, doc_id: str, text: str, version: int, keep_undo: bool) -> None
        # whole-text replacement (reload from disk, a file replaced outside)
    def apply_edits(self, doc_id: str, edits: list[tuple[int, int, str]], base_version: int, one_step: bool = True) -> bool
        # False, untouched, if the surface's version != base_version
    def flush(self, doc_id: str, then: Callable[[int], None]) -> None
        # report every pending change, then call then(version)
    def snapshot(self, doc_id: str, then: Callable[[str, int], None]) -> None
        # the surface's whole text and version, for resynchronising
    def set_diagnostics(self, doc_id, items) -> None
    def set_marks(self, doc_id, kind, lines) -> None
    def set_decorations(self, doc_id, layer, spans) -> None
    def reveal(self, doc_id, at16, select_to16=None) -> None
    def run_command(self, doc_id, name, args) -> None
```

What the surface reports to the core, all on the UI thread through the `Loop`:

```python
surface_changed(doc_id, base_version, changes)   # what the surface did (typing, paste, undo, an applied edit)
surface_cursors(doc_id, selections)              # [(anchor16, head16)], the first is the main one
surface_gutter_click(doc_id, line, kind)
surface_wants(doc_id, what, at16, req_id)        # "completion" | "hover" | "definition"; the core replies through run_command
```

**Versions:**
- The core numbers versions.
- The surface remembers the last version it was told about (`attach` and `set_text` say it), and counts its own changes up from there.
- So when `surface_changed` arrives with `base_version == doc.version`, the core applies it and both sides agree on `version + 1`.

## 5. The three races, and what each side does

1. **A core edit against stale text.** The person typed, the change report is still on its way, and the core sends `apply_edits` with the old version.
   - The surface refuses (`False`).
   - The core then recomputes against the new text, once. A rename or format asks the helper again; Replace All re-reads the file's matches.
   - If it's refused again, the core says plainly that the file changed while it worked and that nothing was replaced.
   - Never apply edits worked out for another version.
2. **A save while changes are in flight.**
   - `save()` calls `flush(doc_id, then)` and writes `Document.text` only in `then(version)`.
   - It records `saved_version`.
   - The Qt surface flushes at once, because `contentsChange` is synchronous. CodeMirror will answer on its next message.
   - This guards typing that hasn't reached the copy yet; give it a test. (It is not backlog 108, which is a different gap: another program writing the file between the change check and the save. 108 stays open.)
3. **The copy drifts** (a bug, or a report the surface couldn't express).
   - When `apply_changes` returns False for a surface report, or when a cheap check after applying fails (the copy's UTF-16 length isn't the surface's), the core calls `snapshot` and replaces its copy and version, and logs one line.
   - Today's "whole text" fallback in `_doc_changed` becomes this path.

## 6. The Qt surface (`forge_qml/qt_editor.py`)

- `QtTextSurface` implements `TextSurface` on the QML editor's `QTextDocument`.
- `contentsChange(at, removed, added)` is already in UTF-16 units. It becomes `(at, at + removed, inserted_text)`, reading the inserted text through a `QTextCursor` as now.
- Keep today's protections:
  - Qt's odd counts at the document's end (`removed < 0`, or a change covering everything) go through `snapshot`.
  - "Cut long lines" tabs report nothing.
  - A deleted document (`RuntimeError`) detaches.
- `apply_edits` uses `beginEditBlock`/`joinPreviousEditBlock` exactly as `_doc_edit` does now, so Undo behaves the same.
- `set_text(..., keep_undo)` must match what the QML does today when a file is reloaded (`inStep` and `unsynced`). Read the current behaviour first and keep it.
- `CodeStyler` stays with the Qt surface, and is untouched in step 4.

## 7. Tests and acceptance

- **A stand-in surface** in Python, recording calls and holding its own text and version, for the core tests on HeadlessLoop:
  - attach, typing, undo-shaped changes
  - each of the three races in §5
  - astral characters (emoji) before and after the cursor, and CRLF files round-tripping
  - cut long lines
  - `lineColOf`/`posOf`/`lineSpan` matching today's results, including the clamping
- **A random-edit test:** 2,000 random edits (inserts, deletes, replacements, emoji included), applied to the stand-in and to a real offscreen `QTextDocument` through `QtTextSurface`. After each batch, the core's copy equals the surface's text and the versions agree.
- **The lost-edit test:** a change in flight, then save. The file on disk has the change. (Not backlog 108; see §5.)
- **Speed:**
  - `code_speed_test` times no more than 10% slower than on the commit before step 4
  - `line_col` on an 8 MB file under 1 ms each, after the first build of the line starts
- **The usual gates:**
  - no assertion changes in existing tests
  - Code 208/68/49 and the full signature snapshot unchanged
  - `ci-smoke.py code`, the three CI Forge suites, `code_grammars_test` (it reads `d.qdoc`: point it at the Qt surface, import only) and `code_speed_test` (the same)
  - the real-Godot LSP check: completion, hover, definition and diagnostics on unsaved text after typing, emoji included in a comment above the cursor

One commit per piece:
1. `text_units` moved
2. `Document` with line index
3. `editor_api` and the stand-in tests
4. `QtTextSurface` and the façade switched over
5. the save flush

Stop for review after piece 4, and again at the end.
