# Forge core-split plan

Status: **approved by the human on 2026-12-15**, with the answers in §7. Implementation starts once Codex's debugger fixes are on `dev`, because they touch the same files. It builds on `docs/forge_core_audit.md` (the read-only audit of `dev` at 0172fab, cited below as "audit §x"), `docs/forge_godot_reality_check.md` and the decisions in `docs/forge_bar.md`. Line numbers are from 0172fab and will drift.

Decisions this plan takes as given (the human, 2026-12-15):
- The QML frontend is frozen.
- GTK 4 and libadwaita are the only active frontend.
- Shipping is a .deb first, with an AppImage fallback, and not Flatpak.
- The editor surface is **provisionally Path B**: a GTK window with CodeMirror 6 in a WebKitGTK view.
- Nothing on the editor surface, the GTK frontend or more packaging starts until this plan is approved.
- LSP and DAP clients stay in the core.

## In plain English

Forge's thinking and drawing are tangled together today. Most of what Forge does lives in one huge Qt object, and the text you type lives inside Qt's own text box. This plan pulls Forge apart into three pieces:
- **`forge_core`:** the part that talks to Godot, Git, the debugger, the language server and the files. It has no Qt and no GTK, and it can be tested with no window at all.
- **`forge_qml`:** today's Qt window, kept working but frozen, so nothing breaks during the move.
- **`forge_gtk`:** the new GNOME window, built later.

It is done in small steps. Each step leaves today's Forge working and passes the same tests. The new window is not started until the core stands on its own.

The text editor inside the new window would be CodeMirror 6, the editor used by many web IDEs. It runs inside a small embedded web view. CodeMirror already does multiple cursors and code folding, which the partner uses every day. This plan only decides where that editor plugs in and how it talks to the core; it doesn't build it.

Rough size: about 6–9 weeks of focused agent work for the core (steps 0–5) before any GTK work. Codex does most of the implementing and Claude reviews, because most of the files involved are shared and risky.

---

## 1. Shape of the result

```
apps/forge_core/      no PySide6, no gi; plain Python 3.12 + standard library (+ already-shipped pure deps)
    loop.py           Loop protocol + Event (the only way core code waits, schedules or hears back)
    loop_headless.py  selectors-based loop for tests
    process.py        subprocess + non-blocking pipes on the Loop (replaces QProcess)
    document.py       Document: text, version, language, edits (no qdoc)
    project.py        folder, file list, scope/search/replace, watch (via Loop.watch_path)
    settings.py       state.json + VS Code settings layering
    commands.py       command registry as data: id, title, default keys, when, handler
    lsp.py            LspClient (port of huginn_code.py:911-1090)
    dap.py            DapClient + Debugger model (port of huginn_debug.py:384+)
    build.py          Builder (port of huginn_build.Builder) + Lines as a plain list model
    git.py            the parsers (huginn_code.py:1265-1425) + operations as services
    godot.py          Godot attach/launch config, version choice (one answer to "which Godot")
    workspace.py      Workspace: what Code(QObject) does, as plain Python with Events
    editor_api.py     the contract every frontend's text surface implements (section 4)
apps/forge_qml/       the frozen QML frontend
    qt_loop.py        Loop on QTimer / QSocketNotifier / QFileSystemWatcher
    facade.py         Code(QObject): Slots/Properties/Signals that forward to Workspace
    qt_editor.py      editor_api on QTextDocument (today's _doc_edit, CodeStyler, u16)
apps/forge_gtk/       new; empty until the plan is approved and step 5 lands
apps/qml/Code.qml     stays where it is (flat-installed QML; AGENTS §5.5)
apps/huginn_code.py   a shim: `from forge_qml.facade import *` + the old public names (tests, huginn_app.py)
```

**Why real packages and not flat prefixed files.** The audit recommended flat `forge_core_*.py` files, because build.sh and Software Update install `apps/*.py` flat (audit §f). Two things have changed since then:
- The human asked for packages.
- Forge now ships as a .deb, whose layout we control.

So step 0 is a small ARCHITECT change: `scripts/build.sh` (:520-521) and `apps/huginn_osupdate.py` (:435-436, and its "every file compiles" check, :272) also copy `apps/forge_core/`, `apps/forge_qml/` and `apps/forge_gtk/`. That keeps the Sunna image working while Sunna is paused. The .deb is laid out the same way.

**Rules, each enforced by a test** (modelled on `scripts/tests/app_split_test.py`):
1. Nothing under `forge_core/` imports `PySide6`, `shiboken6`, `gi` or `huginn_app`, directly or through what it imports. The test imports every core module in a fresh interpreter with those names poisoned in `sys.modules`.
2. `forge_core` never imports `forge_qml` or `forge_gtk`.
3. `forge_qml` and `forge_gtk` never import each other.
4. Core objects aren't QObjects or GObjects. Frontends subscribe to core `Event`s.

**The Godot modules Games also uses move into `forge_core`** (the human's answer to question 3). That means `huginn_build`, `huginn_godot`, `huginn_godot_link`, `huginn_godot_scene` and `huginn_code_game`, which Games and Godot Manager also import (AGENTS §4). Each move is one commit: the module moves, its Qt part goes to `forge_qml` (or stays with its Qt-only user), and every importer (`huginn_gametesting` for Games, `huginn_app.py` for Godot Manager and Forge, `huginn_budgets`, Forge's own files, and the tests that import them: `game_testing_test`, `godot_manager_test`, `ship_test`, `signin_test`, `included_test`, `tools_directory_update_test` and the `code_*` suites) changes in the same commit. Then `ci-smoke.py` with no arguments shows that Games and the rest still load. `huginn_vcs` and `huginn_ai` stay where they are for now: the core imports their pure top halves.

## 2. The loop and events (the seam everything hangs on)

`forge_core/loop.py`, about 150 lines:

```python
class Event:            # connect(fn) -> handle, disconnect(handle), emit(*args); runs callbacks in order, on the UI thread
class Loop(Protocol):
    def post(self, fn): ...                      # from any thread -> run on the UI thread soon
    def later(self, ms, fn) -> Handle: ...       # one-shot timer; Handle.cancel()
    def every(self, ms, fn) -> Handle: ...       # repeating timer
    def watch_fd(self, fd, fn) -> Handle: ...    # fd readable
    def watch_path(self, path, fn) -> Handle: ...# file or folder changed (debounced by the caller)
```

Three implementations:
- **`QtLoop`** in `forge_qml`: `QTimer`, `QSocketNotifier` and `QFileSystemWatcher`. `post` uses today's `_back = Signal(object)` trick (huginn_code.py:1949, 1960).
- **`GLibLoop`** in `forge_gtk`: `GLib.idle_add`, `GLib.timeout_add`, `GLib.unix_fd_add_full` and `Gio.FileMonitor`.
- **`HeadlessLoop`** in `forge_core`: `selectors`, a thread-safe queue, a timer heap, and mtime polling for paths. Tests drive it with `run_until(cond, timeout)`.

What this replaces in today's code:
- 18 `_back.emit` sites become `loop.post`.
- 24 `QTimer`s and 12 `singleShot`s become `later`/`every`.
- `QProcess` (in `LspClient`, `DapClient`, `Builder`, `Kernel`, `StudioSetup` and 12 places in `Code`) becomes `forge_core.process.Process`. That is `subprocess.Popen` with `O_NONBLOCK` pipes on `watch_fd`, exit seen through the pipe's EOF plus `waitpid(WNOHANG)`, and the same `started`/`line`/`finished` events.

**Threads.** Work that blocks (Git, file search, downloads) keeps using `threading.Thread`, and reports back only through `loop.post`. An audit item still open is that 32 `subprocess` calls in huginn_code.py aren't checked for running on the UI thread (audit §g, risk 7). Step 4 lists them, and moves any that block the UI thread onto a thread. GTK would freeze in the same places Qt does.
See [GTK blocking calls](forge_gtk_blocking_calls.md) for subprocess timeouts and the asynchronous entry points GTK should use.

**Linux only.** The human's answer to question 4: Linux is the target. Core code may use Linux and Unix APIs freely (`fork`, `setsid`, `pwd`/`grp`, `/proc`, Linux paths). If Windows comes back one day, with Sunna OS and Qt/QML, clean-up is expected and accepted.

## 3. Moving out of the god object

`Code(QObject)` (huginn_code.py:1934-8638) has 206 Slots, 68 Properties, 54 Signals and 47 sections. The plan moves it out **section by section**, not in one rewrite. For each section:
1. Its logic moves to a core service (`Workspace` or a service it owns).
2. The section's Slots in `Code` become one-line forwards.
3. Its Properties read from the service, and its Signals are re-emitted from core `Event`s.
4. QML is unchanged.

The section's tests must pass before and after; that is the check that behaviour didn't change.

Order, from least to most coupled:
1. Settings and state (`_load_state`, `setting`, `setSetting`, :2061-2150).
2. Git (parsers unchanged; operations from :4978-5866, 7223-7300).
3. Project and search (`list_files`, `search_files`, Replace All, workspaces).
4. Build and run (`Builder` port), and Godot (version choice, launch and attach configs).
5. LSP (`LspClient` port; requests and results as plain dicts).
6. Debugger (`DapClient`/`Debugger` port; breakpoint store; the attach workflow Codex adds).
7. Notebooks, AI, tests, remote and container, Deck, shipping (small; each is already "pure top, Qt bottom").
8. Documents and the editor contract (section 4). This is last, because everything above reads documents.

The command palette's 166 commands live as a JS array in Code.qml:222-396. They become `forge_core.commands` data: id, title, default keys, `when`, and a handler that names a Workspace method. QML keeps its array until step 5, then reads the registry through the façade. GTK reads the registry directly.

## 4. Documents, the text surface, and where CodeMirror plugs in

### Who owns the text
- **While a tab is open, the frontend's text surface owns the text and its undo history.** For QML that is `QTextDocument`, as today; for GTK with Path B, it is CodeMirror's `EditorState`.
- **The core keeps a mirror:** `Document.text` and `Document.version`. It is updated from every change the surface reports. That is what Forge does today (`_took`, huginn_code.py:3120-3150).
- **The core never writes the surface's text directly.** It asks for edits: `apply_edits(edits, base_version, one_undo_step)`. The surface refuses the edits if its version has moved on, and the core retries against the new text. This means a core edit never overwrites typing that came after it. (Backlog 108, another program writing the file between the change check and the save, is a separate gap and stays open.)

### `forge_core/editor_api.py`, the contract
```python
class TextSurface(Protocol):          # implemented by forge_qml.qt_editor and forge_gtk.cm_surface
    def open(self, doc_id, text, language, version): ...
    def apply_edits(self, doc_id, edits, base_version, one_step=True) -> bool: ...
    def set_diagnostics(self, doc_id, items): ...          # range, severity, message
    def set_marks(self, doc_id, kind, lines): ...          # breakpoints, stopped line, git changes
    def set_decorations(self, doc_id, layer, spans): ...   # semantic colours, inline values, inlay hints
    def reveal(self, doc_id, pos, select_to=None): ...
    def run_command(self, doc_id, name, args): ...         # "fold-all", "add-next-occurrence"...
# and events the surface raises into the core:
#   changed(doc_id, version, changes)   cursors(doc_id, selections)   gutter_click(doc_id, line, kind)
#   wants_completion(doc_id, pos, req_id)  wants_hover(doc_id, pos, req_id)  wants_definition(doc_id, pos)
```

**Offsets are UTF-16 code units on the wire.** That is how CodeMirror, Qt and LSP all count. `Document` converts to Python indices only where it slices text, using today's `huginn_code_more.u16`/`from16`. Path A would have favoured code points; with Path B as the provisional choice, UTF-16 everywhere means one conversion point instead of three.

### Path B's integration point (planned here, not built)

The text surface is `forge_gtk/cm_surface.py`: a `WebKit.WebView` (WebKitGTK 6, GTK 4) running a bundled CodeMirror 6 page.

**Loading.**
- The page is served from a custom URI scheme, `forge-editor://`, registered with `WebKitWebContext.register_uri_scheme`.
- It comes only from the bundle installed with Forge. It doesn't use `file://` or the network.
- A strict Content-Security-Policy is set: `default-src forge-editor:`, with no `connect-src` and no inline script.
- `decide-policy` refuses every navigation away from the page.
- Developer extras are off in release builds.

**JS → Python.**
- One script message handler, `window.webkit.messageHandlers.forge.postMessage(json)`, through `UserContentManager.register_script_message_handler`.
- Every message is JSON: `{v: 1, type, doc, ...}`.
- Python checks `type` against a fixed list and the field types before acting. The page is treated as untrusted input even though we ship it, because it renders file content.

**Python → JS.**
- `WebView.call_async_javascript_function("forge.receive(msg)", {"msg": …})`, with the message passed as a **GVariant argument**.
- File text is never pasted into a JavaScript string. This is the main injection guard, and it gets a test that opens a file containing `</script>`, `` ` ``, `${}` and U+2028.

**Messages.** These are the `TextSurface` methods and events above, one message type each. Each request carries a `req` id, which async replies (completion, hover) answer.

**What CodeMirror does by itself, with no core round trip:**
- typing, undo and redo
- multiple cursors (`EditorSelection` with several ranges, "select next occurrence", rectangular selection)
- folding (the fold gutter and `foldService`; indentation-based for GDScript, since Godot's LSP sends no folding ranges, as the reality check found)
- search in the file
- bracket matching and auto-close
- the indentation itself

Forge's keybindings are mapped onto CodeMirror commands in the page's keymap, generated from `forge_core.commands`.

**What goes to the core:**
- **Changes**, batched per animation frame. Each is one `changed` message with CodeMirror's change set as `[from, to, insert]` triples and the new version.
- **Completion:** a CodeMirror `CompletionSource` that sends `wants_completion` and awaits the reply. The core runs LSP and filtering, as today.
- **Hover:** `hoverTooltip`, the same way.
- **Diagnostics:** `@codemirror/lint`'s `setDiagnostics`, pushed by the core.
- **Gutter:** a custom gutter for breakpoints, the stopped line and Git marks, pushed by the core. Clicks go back as `gutter_click`.

**Highlighting.**
- CodeMirror needs a GDScript language: a Lezer grammar, or a `StreamLanguage` mode. Whether a usable one exists, and under what licence, is **not checked**; that is a question for the research pass.
- The fallback is `huginn_textmate` tokens sent from the core as decorations, a viewport at a time. It is unmeasured over the message bridge.

**Keys and focus.**
- GTK's application shortcuts (`Gtk.ShortcutController` at window scope) take only the keys the command registry marks as global, such as the palette, F5 and Ctrl+P.
- Everything else reaches the web view.
- A test drives the key list and checks that no editing key is swallowed by GTK, and no global key is lost inside the page.

**The bundle.**
- CodeMirror 6 (MIT) and the few `@codemirror/*` packages needed, built once with esbuild into one JS file and one CSS file.
- Checked in as `apps/forge_gtk/vendor/codemirror/` (the human's answer to question 5). The built `*.js` sits beside its source (`package.json`, the lock file, `src/`). A `README.md` there gives the version, the build command, the SHA-256 of each built file and the MIT licence text. AGENTS.md lists the bundle as an exception: it is updated only through the documented build command, never by hand.
- No Node at install time.
- The look follows `tokens/tokens.json` through CSS variables set by Python at load.

**Tests without a screen.**
- The core side of every message is tested with a stand-in surface: a Python class that implements `TextSurface` and records calls.
- The page itself is tested headless with WebKitGTK under a virtual display, or GTK's Broadway backend. Neither is set up in CI today (audit §f), so this is ARCHITECT work in step 5.

## 5. Steps, with gates

Each step is one or more commits that change no behaviour, unless the step says otherwise. Each must pass, before it is pushed:
- `ci-smoke.py code`
- the three CI Forge suites (`code_intellisense_test`, `code_speed_test`, `code_grammars_test`)
- every `scripts/tests/code_*` suite that ran green before the step

The baseline failures are recorded per AGENTS §8.11.

| Step | What | Who | Gate added | Rough size |
|---|---|---|---|---|
| **0** | Codex's debugger fixes and attach UI land first (huginn_debug.py and huginn_code.py change under them, so the split waits). build.sh and Software Update install the three packages, in a commit of its own, checked with unit tests and a copy into a fake root (the ISO build is deferred: backlog 175). Empty `forge_core/` with `loop.py` and `loop_headless.py`, and the import-rule test | Codex implements; Claude reviews (ARCHITECT files) | `forge_core_imports_test` (rules 1–3) | 0.5 week after Codex's work (done 2026-12-15) |
| **1** | Split `huginn_code.py` into `forge_qml/` modules by section, with no logic change. `huginn_code.py` becomes a shim keeping every public name (the 42 `code_*` tests and `huginn_app.py:316-322, 438` import it) | Codex (mechanical); Claude reviews the shim | `code_names_test`: every name tests and huginn_app use still resolves | 1–1.5 weeks |
| **2** | `forge_core.process` and the ports of `LspClient`, `DapClient`/`Debugger`, `Builder`, `Kernel` and `StudioSetup`. Guard the module-level Qt imports in huginn_build, huginn_godot, huginn_notebook, huginn_code_ai, huginn_code_game and huginn_code_studio. The Qt adapters wrap the core clients | Codex; Claude reviews the guards (Games imports huginn_code_game) | Core tests for each client on `HeadlessLoop`, against stand-ins **and** a real Godot 4.8 editor (the reality-check harness) | 2 weeks |
| **3** | Sections 1–7 of §3 move into `Workspace`; `Code` becomes a façade for them. Command registry and settings become data. About 22 tests gain a core version (audit §f) | Codex, one section per commit; Claude reviews sections 4–6 | Each section's core test | 2–3 weeks |
| **4** | `Document` without `qdoc` (the contract: `docs/forge_text_surface.md`). `editor_api.TextSurface`, and `forge_qml.qt_editor` implementing it on QTextDocument (today's `_doc_edit`, `CodeStyler`, `u16`). Versioned `apply_edits`. The subprocess-on-UI-thread list from §2 | Claude designs the contract; Codex implements; Claude reviews (highest regression risk: undo blocks, lost edits) | A stand-in-surface test of the edit/version protocol, and a lost-edit race test (typing in flight at save; not backlog 108) | 1.5–2 weeks |
| **5** | Readiness for GTK, not GTK itself: a headless core smoke test (open the sample Godot project, complete, hover, breakpoint, run, all with no Qt), and the CI wiring for it | Codex; Claude reviews | `forge_core_smoke` in CI | 0.5 week |

**Total: about 6–9 weeks** for steps 0–5. Steps 2 and 3 can overlap once step 1 lands, if two agents take disjoint sections. The audit's phases 1–4 estimate was 5.5–9 weeks; this adds the package step and the headless smoke test.

The **GTK frontend** (window, tree, tabs, the CodeMirror surface, debug and build panels, VTE terminal, Git panel, palette, portal file choosers, single instance) is the next plan, written after this one is approved and step 4 has landed. From the reality-check estimate for Path B it is about 5–8 weeks.

## 6. What could go wrong

1. **Step 4 (who owns the text).** Today's correctness rests on Qt's undo blocks and UTF-16 offsets. The versioned `apply_edits` and a race test are the guard. QML stays the frontend that CI checks until GTK has its own tests.
2. **Codex's fixes land in the same files.** The split waits for them (step 0), so the two don't conflict.
3. **Shared modules.** Guarding Qt imports in huginn_build, huginn_godot and huginn_code_game touches what Games, Godot Manager and the shell use. Each guard gets `ci-smoke.py` with no arguments (all apps), not just `code`.
4. **Path B is provisional.** The contract in §4 is written so that a GtkSourceView surface (Path A) could implement the same `TextSurface`. Only the offset unit would change, and `Document` would convert. If the human switches paths, steps 0–4 don't change.
5. **New dependencies.** The core adds none. The GTK step will need `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-webkit-6.0`, `gir1.2-vte-3.91` and the CodeMirror bundle. The exact package names on Ubuntu 24.04 and 26.04 are not checked. They need ARCHITECT approval and a package check before step 5's successor.
6. **WebKit cost.** Memory and start-up time with one web view per tab versus one shared view are unmeasured. The GTK plan should start with a one-day spike measuring both on a 5,000-line GDScript file.

## 7. The human's answers (2026-12-15)

1. **Real packages: yes.** The build.sh and Software Update change that copies the package folders comes first, as a commit of its own.
   - **How step 0 is checked (revised by the human, 2026-12-15).** Sunna OS is on hold, and Forge's target is Ubuntu/Debian + GNOME on the test bench, run from source or as a .deb, not a Sunna ISO. So the check is three things:
     - the unit tests: copying, nested folders, links, `..` paths, removal, rollback
     - the build script's copy step run into a small fake root
     - Forge run from source on the test bench once the core split lands
   - The first two passed on 2026-12-15, so step 1 may start.
   - **Deferred gate (backlog item 175):** full ISO build of folder-copy change deferred to Sunna OS revival. Step-0 verification: unit tests + minimal copy check + run from source on test bench. The full ISO must be built and booted before any future Sunna OS update is promoted.
   - When Sunna OS revives, item 175 must be done first:
     - build the ISO from that commit
     - boot it on the bench or in a VM
     - check that the package folders ship
     - check that Software Update copies them, including on a system from before the change: its first update runs the old updater, which doesn't copy them
2. **`huginn_code.py` stays as a forwarder** until the QML Forge retires. It holds no logic, only re-exports. Functions change in `forge_core` or `forge_qml`, never in the forwarder. A test checks that it contains nothing but imports and re-exports.
3. **The Godot modules Games uses move into `forge_core`.** Games' imports change in the same commit, with a test that Games loads afterwards (§1).
4. **The core on Windows: not a rule.** Linux is the target; see §2.
5. **The CodeMirror bundle is checked in**, at `apps/forge_gtk/vendor/codemirror/`, with its README and source, and the AGENTS.md exception (§4).

Also decided:
- Windows is deferred until Sunna OS reintegration resumes. The QML frontend stays frozen but not deleted, so that path stays open.
- Partner testing uses WSLg, a Linux VM or a Linux machine.
- Packaging is a .deb first with an AppImage fallback, Linux only.

## 8. Parallel read-only research (ChatGPT Deep Research)

The human asked for a Deep Research pass alongside this plan. Claude can't start it, so the prompt is in the reply to the human, and its findings get folded in here before step 0. What it is asked to check:
- section 1's package rules against the code
- the list of `QProcess`, `QTimer` and Qt imports per file
- the 32 subprocess calls on the UI thread
- whether a CodeMirror 6 GDScript language exists, and its licence
- WebKitGTK 6's `call_async_javascript_function` and message handler API as Ubuntu 24.04/26.04 ship it
- the Ubuntu package names in §6.5
