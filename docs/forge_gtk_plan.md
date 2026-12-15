# Forge GTK window plan (Path B)

Status: **proposed, for the human's approval.** No GTK code exists, and none starts until this plan is approved. It builds on:
- the finished core split: `docs/forge_core_plan.md`, steps 0–5
- the text-surface contract: `docs/forge_text_surface.md`
- the blocking-call list: `docs/forge_gtk_blocking_calls.md`
- the decisions in `docs/forge_bar.md`

Path B is provisional: a GTK 4 and libadwaita window, with CodeMirror 6 in a WebKitGTK 6.0 view for the text.

## In plain English

Forge's thinking part no longer needs any window. This plan is about building the new GNOME window around it.

**The first milestone** is a window your partner could try for a real session:
- a file tree, tabs, and an editor with completion, errors, hover and go-to-definition
- multiple cursors and code folding
- a debugger panel with breakpoints, the call stack and variables
- running a scene or the project, a terminal, a command palette, and a small Godot versions panel

Git, project search and settings come right after, so the whole bar is covered. Notebooks, AI and shipping come later.

**The editor inside the window is CodeMirror 6**, running in a small built-in web view that can only load Forge's own files. It talks to the core by messages. It follows the same rules the Qt editor follows today: numbered copies, stale edits refused, and saves that wait for your last keystroke.

**It starts with a three-day trial** that measures memory, start-up, typing speed, keyboard shortcuts and input methods. If the trial fails clear limits, we switch to GNOME's own code view (Path A) before building on the web view. Because the core no longer depends on any window, that switch would only replace the editor piece.

**It ships as a .deb for Ubuntu and Debian.** The first full check is on the test bench: open a Godot project, edit, complete, stop at a breakpoint, run a scene and save.

Rough size: about 6–9 weeks to the first milestone, and about 2–3 more to cover the whole bar.

---

## 1. What lands first, and what waits

**Milestone 1 (M1): a usable session.** Each line below is one reviewable step, in this order.

| Step | What | Done when |
|---|---|---|
| G0 | **Trial** (2–3 days): a bare `Adw.ApplicationWindow` with one `WebKit.WebView` running the CodeMirror bundle. No Forge features yet. | The §4 measurements are written down and pass (or trigger Path A) |
| G1 | The CodeMirror bundle checked in (§2.3), with its README and build script | It rebuilds byte-identical from its lock file |
| G2 | `forge_gtk/cm_surface.py`: the `TextSurface` over the web view (§2) | The contract tests (§5) pass against the real web view |
| G3 | The shell: `Gtk.Application` (single instance, opening files from the command line); `Adw.ApplicationWindow` with a header bar; a file tree (`Gtk.ListView` on a `TreeListModel`, fed by `Workspace`); tabs (`Adw.TabView`/`Adw.TabBar`); open, save, close, reload from disk; `GLibLoop` | You can open a project, edit, save and close without losing anything |
| G4 | Language features: completion, hover, diagnostics and go-to-definition through `Workspace` | The real-Godot check on the bench passes (§6) |
| G5 | Running and debugging: a build/run output panel; run project and run scene; the breakpoint gutter; a debugger panel (stack, variables with objects opening, watch, breakpoint list, step/continue/stop); Attach to Running Godot; the Keep Debug Server Open note | Reality-check debugger items pass in the GTK window |
| G6 | Terminal: `Vte.Terminal` per tab, started in the project folder (`spawn_async`); several terminals | It opens, runs, resizes, closes, and the shell gets the project environment |
| G7 | Command palette: an `Adw.Dialog` with a search list over `forge_core.commands`; key bindings generated from the same registry (§2.6) | Every command with a key works with focus in the editor, the tree and the terminal |
| G8 | Godot versions panel: installed versions, the version this project uses, install, remove, set default. Uses `forge_core.godot` only; downloads run off the main thread | Install and remove a real version on the bench |
| G9 | First end-to-end check on the test bench (§6) | Passed, and written down |

**Milestone 2 (M2): the rest of the bar.**
- Git panel: status, stage, commit, diff, branches, blame in the gutter
- project search and replace
- settings (a small `Adw.PreferencesDialog`)
- problems list and outline

**Later (M3+):**
- notebooks, the AI panel, tests panel, Steam Deck, shipping, remote and containers, Perforce/LFS
- shader preview, minimap, sticky scroll, inlay hints, CodeLens
- extensions UI

The core already does the logic for all of these. Each needs a GTK view.

**Not in GTK:** the QML Forge stays frozen and in the repo (the decision of 2026-12-15).

## 2. The text surface: WebKitGTK 6.0 and CodeMirror 6

### 2.1 Loading, and what the page may do

- **One `WebKit.WebView` per editor group**, not one per tab. Each open file is a CodeMirror `EditorState`, swapped into the one view on tab change (`view.setState`). Undo history lives in each state, so it survives tab switches. The trial (G0) measures this against one view per tab.
- The page is served from a custom scheme, `forge-editor://`:
  - registered with `WebKit.WebContext.register_uri_scheme`
  - answered only from files in `apps/forge_gtk/vendor/codemirror/dist/` and `apps/forge_gtk/editor/`, never the network or `file://`
  - responses go through `WebKit.URISchemeResponse` with the header `Content-Security-Policy: default-src 'none'; script-src forge-editor:; style-src forge-editor:; img-src forge-editor: data:; font-src forge-editor:`
  - the same policy is also set in a `<meta http-equiv>` in the page. No `connect-src`, so no fetch or WebSocket can leave the page.
  - the exact WebKitGTK 6.0 calls are to be confirmed in G0 against the installed typelib (`gir1.2-webkit-6.0` 2.52 on Ubuntu 24.04)
- **Settings:**
  - developer extras off (on only with `FORGE_DEBUG_WEB=1`)
  - no file access from file URLs, no WebGL, no WebAudio, no window opening, no plug-ins
  - an ephemeral network session
- **`decide-policy`** refuses every navigation away from the page, and every new window.
- The context menu shows only Cut, Copy, Paste and Select All.

### 2.2 Messages: the transport and their shapes

**Transport.**
- **Page → Python:** `window.webkit.messageHandlers.forge.postMessage(json_string)`, received through `UserContentManager.register_script_message_handler("forge", None)` and its `script-message-received::forge` signal.
- **Python → page:** `WebView.call_async_javascript_function("forge.receive(msg)", -1, GLib.Variant("a{sv}", {"msg": GLib.Variant("s", json_string)}), None, None, None, done)`. The page `JSON.parse`s `msg`.
- File text always travels as data inside a JSON string. It is never pasted into JavaScript source. A test opens a file containing `</script>`, `` ` ``, `${}`, ` ` and invalid surrogates.
- **Both directions are one ordered channel each.** Messages from the page arrive in the order sent. That ordering is what makes `flush` work.
- **Python checks every incoming message** against a fixed schema before acting: `type` in a fixed list, field types, offsets within the document, and the version an integer. The page renders untrusted file content, so its messages are treated as untrusted input. A bad message is dropped and logged once per session.

**Messages.** Every message is `{"v": 1, "type": …, "doc": <doc_id>, …}`. Offsets are UTF-16 code units, which is what CodeMirror uses natively, as the contract requires.

| Direction | type | Fields | Contract call |
|---|---|---|---|
| Py → page | `attach` | `text, version, lang, readOnly, tabSize, indentUnit` | `attach` |
| Py → page | `detach` | — | `detach` |
| Py → page | `setText` | `text, version, keepUndo` | `set_text` |
| Py → page | `applyEdits` | `edits: [[from, to, insert]…], base, oneStep, req` | `apply_edits` |
| page → Py | `applied` | `req, ok` | its result |
| Py → page | `flush` | `req` | `flush` |
| page → Py | `flushed` | `req, version`, sent **after** any pending `changed` | `then(version)` |
| Py → page | `snapshot` | `req` | `snapshot` |
| page → Py | `snapshotted` | `req, text, version` | `then(text, version)` |
| page → Py | `changed` | `base, changes: [[from, to, insert]…]` | `surface_changed` |
| page → Py | `cursors` | `selections: [[anchor, head]…]`, the main one first | `surface_cursors` |
| page → Py | `gutter` | `line, kind` | `surface_gutter_click` |
| page → Py | `wants` | `what: completion\|hover\|definition, at, req` | `surface_wants` |
| Py → page | `answer` | `req, items \| text \| none` | the reply to `wants` |
| Py → page | `diagnostics` / `marks` / `decorations` / `reveal` / `command` | as in the contract | the same names |
| page → Py | `command` | `id` | a global command pressed inside the editor (§2.6) |
| page → Py | `ready` | `bundleVersion` | the page loaded; Python then sends `attach` |

### 2.3 How the page keeps the contract

- **Versions:**
  - The page keeps one counter per document, set by `attach` and `setText`.
  - CodeMirror's `updateListener` collects the change sets of every transaction that changed the document. It posts them as **one** `changed` per animation frame, as `[fromA, toA, inserted]` triples from `ChangeSet.iterChanges`, each against the text the previous one left. Then it adds 1 to its counter.
  - So the page and the core agree on the version after every report.
- **Stale edits are refused.** On `applyEdits`, the page refuses (`applied ok: false`) when:
  - `base` isn't its counter
  - or it has changes it hasn't posted yet
  - or any range is reversed, out of the document or overlapping

  This is the same rule as `QtTextSurface` and the stand-in. Otherwise it applies all edits as one transaction (`userEvent: "forge.apply"`, one undo step when `oneStep`), which then comes back as an ordinary `changed`.
- **Saves wait.** `flush` makes the page post its pending `changed` at once, then `flushed`. The core writes only in `then(version)`. Save in GTK is therefore always asynchronous, and the Save action greys out until `flushed` arrives. A 2-second limit gives "Couldn't save: the editor didn't answer", and nothing is written.
- **Drift** (§5.3 of the contract): the core asks for `snapshot` and replaces its copy.
- **Read-only cut long lines** show the cut text with `EditorState.readOnly`, and send no `changed`.

### 2.4 What CodeMirror does itself

These don't round-trip through the core:
- typing, Undo and Redo
- **multiple cursors:** `EditorSelection` with several ranges, `selectNextOccurrence` (Ctrl+D), `selectSelectionMatches`, Alt+click to add a cursor, rectangular selection (Alt+drag, Shift+Alt+arrows), and Escape back to one cursor
- **folding:** the fold gutter with arrows, fold or unfold at the cursor, fold all, unfold all
  - ranges come from indentation for GDScript, because Godot's language server offers no folding ranges (reality check)
  - a small `foldService` from `apps/forge_gtk/editor/`, plus `#region`/`#endregion`
  - folds are remembered per file, through a `cursors`-style message saved in the workspace state
- in-file search and replace (`@codemirror/search`)
- bracket matching and closing, indentation
- input methods (WebKit's own) and screen-reader text (CodeMirror's ARIA)

**The partner's exact multi-cursor and folding actions are still to come.** When they arrive, each becomes a named key binding and a test in G7.

### 2.5 GDScript colouring

- Today Forge colours GDScript with its own rules (the keyword list in `forge_core/languages.py`). No third-party grammar is needed for parity. G1 writes a CodeMirror `StreamLanguage` mode generated from that same list, plus strings, numbers, comments, annotations (`@export`, `@onready`), `$NodePath` and `%UniqueName`, and `func`/`class_name`/`signal` names.
- Other languages use CodeMirror's own packages where Forge has them (Python, JSON, C#, C/C++, shaders as C-like).
- Whether a maintained Lezer GDScript grammar exists isn't checked. It isn't needed for M1. If one turns up with an MIT-compatible licence, swapping it in is a bundle change.

### 2.6 Keys

- `forge_core.commands` is the one list. It says which keys are **global** (palette, F5, Ctrl+P, Ctrl+S, Ctrl+Shift+B, terminal toggle…) and which are **editing** keys.
- With focus outside the web view, a window-level `Gtk.ShortcutController` handles the global keys.
- Inside the web view, the page's CodeMirror keymap is generated from the same list at bundle-load time. Global keys post `{"type": "command", "id"}`, and editing keys run CodeMirror commands. So a global key works wherever the focus is, without GTK and the page fighting over it.
- A test walks the whole list in both focus places.

### 2.7 The bundle (the AGENTS.md exception)

`apps/forge_gtk/vendor/codemirror/` contains:
- `package.json` and `package-lock.json`, pinning `@codemirror/{state,view,commands,language,search,autocomplete,lint}` and `@lezer/highlight`
- `src/` (our entry file)
- `build.sh` (esbuild; one `forge-editor.js`, one `forge-editor.css`)
- `dist/` (the built files, checked in)
- `README.md`: the versions, the build command, the SHA-256 of each file in `dist/`, the MIT licence text of each package, and how to update

A test checks the README's SHA-256 against `dist/`.

**Prerequisite:** this machine's WSL has no Node.js. Building the bundle needs Node.js and npm on the developer machine only, never on users' machines or in the .deb. G1 installs a pinned Node LTS tarball under `~/.local` (no sudo), outside the repo. That is a developer tool, not a Forge dependency, but it's named here for approval.

## 3. The blocking-call checklist

`docs/forge_gtk_blocking_calls.md` lists every place the Qt window waits on its thread today. The GTK window follows it in three ways:
1. **Only async forms.** GTK code calls the async forms named there (`workspace.git_async(...)`, `openFolder_async`, …), never the synchronous ones.
2. **A static test.** `scripts/tests/forge_gtk_blocking_test.py` reads the doc's tables, walks `apps/forge_gtk/` with `ast`, and fails on any call to a listed synchronous method that doesn't go through its async form. Exceptions need a comment with a reason, and the test lists them.
3. **A watchdog at run time.** In debug runs (`FORGE_DEBUG_LOOP=1`), `GLibLoop` times each main-loop dispatch and logs a stack for any over 50 ms. G9's end-to-end check runs with it on and must log none for the scripted session.

New blocking calls found while building GTK go into the doc in the same commit.

## 4. When to switch to Path A, and what it costs

**G0 measures these on the test bench,** with the frozen QML Forge on the same project as a reference:

| Measure | Limit for Path B |
|---|---|
| Start to editable text, warm | ≤ 1.5 s |
| Memory, one window, 20 open GDScript files of 5,000 lines | ≤ 350 MB RSS for the whole app, web process included |
| Typing latency on a 5,000-line file (key to paint) | p95 ≤ 16 ms |
| Message round trip (completion request to items shown, stand-in server) | p95 ≤ 30 ms |
| Input methods (IBus: a compose key, an accented character, a CJK input) | work |
| Global shortcuts with focus in the editor | all work (§2.6) |
| Screen reader (Orca) reads the line and the cursor | works |

**If any limit fails and can't be fixed within the trial, switch to Path A** (GtkSourceView 5, `gir1.2-gtksource-5`, 5.12 on Ubuntu 24.04). The human decides, from the written measurements.

**What the switch costs now that the core needs no window:**
- `forge_gtk/cm_surface.py` and the bundle are replaced by `forge_gtk/sourceview_surface.py`, implementing the same `TextSurface`.
- `GtkTextIter` counts characters, so the adapter converts to UTF-16 with `forge_core.text_units` (one place).
- Multiple cursors and folding have to be built: the reality check's estimate is 3.5–5 weeks.
- The shell, the panels, the core and its tests don't change.
- Rough cost: 5–7 weeks for Path A's text surface, against 2–3 for Path B's.

Switching later, after M1, costs the same plus any page-specific features built by then. That's why the trial comes first.

## 5. Tests

- **The contract on the real web view.** A WebKit test harness (`scripts/tests/forge_gtk_surface_test.py`) runs the same scenarios as `code_text_surface_test` and `forge_core_editor_races_test` against the real page:
  - 2,000 random edits, emoji included
  - stale `applyEdits` refused
  - flush before save
  - drift and snapshot
  - range checks
  - the hostile-text message test from §2.2
- **Unit tests in Python** for the message schema check, the scheme handler (path escapes refused, only `dist/` and `editor/` served) and the CSP header.
- **GTK smoke:** start the app on a sample project, open a file, render one frame (`Gtk.WidgetPaintable` snapshot to PNG), quit with no errors. This is the GTK version of `ci-smoke.py`.
- **Where they run:**
  - **WSLg** for quick iteration: GTK 4 and WebKit run there with software rendering. The four `gir1.2-*` packages aren't installed in WSL yet, and installing them needs sudo, which asks for a password. That needs the human once (§8).
  - **CI:** a later job installs the packages on the GitHub runner and runs the smoke and surface tests under a headless Wayland compositor (`weston --backend=headless`). That is ARCHITECT work in G2, and its feasibility is to be confirmed there.
  - **The test bench** (Ubuntu or Debian with GNOME, real GPU, Wayland) is the real target. The trial measurements and every end-to-end check run there. The human has offered to run checks on it.

## 6. The first end-to-end check (G9)

On the test bench, with Godot 4.8's editor open on the reality-check sample project (`~/forge-check/sample` copied over), from the .deb:
1. Open the project folder in Forge.
2. Open `player.gd`. Type `player.` and see completion with `take_damage` and `health`.
3. Type an error and see it underlined. Hover a function and see its signature. Ctrl+click goes to its definition.
4. Put two cursors on two lines with Ctrl+D or Alt+click, type, and Undo it as one step. Fold `take_damage`, then unfold it.
5. Set a breakpoint in `take_damage`. Debug › This Scene: it stops there, and the stack, variables (open `player`) and a watch on `player.health` show.
6. Step, continue, and stop while paused: the game ends.
7. Run the project from the build panel, and see its output.
8. Open a terminal and run `git status`.
9. Save, and check the file on disk, including the last keystroke.

A script drives steps 2–7 through the same backend calls as the reality check. Steps 4 and 9 are also done by hand. The results go into `docs/forge_godot_reality_check.md` as a dated GTK section.

## 7. Packaging: the .deb first

- **Name and identity, proposed:**
  - package `forge-ide`
  - command `forge`
  - application id `org.huginn.Forge` (internal names stay `huginn`, as AGENTS.md says)
  - desktop file `org.huginn.Forge.desktop`, shown as "Forge"
  - icon from `branding/` or a new Forge mark: a question for the human
- **Layout:**
  - `/usr/lib/forge/` holds `forge_core/` and `forge_gtk/` (with `vendor/codemirror/dist/` and `editor/`), plus the flat `huginn_*` modules the core imports (today `huginn_code_more`, `huginn_store`, `huginn_vscode`, `huginn_textmate`, `huginn_lsp_tcp`, `huginn_debug` and about 15 more)
  - `apps/data/grammars/` for the TextMate colouring the core still uses
  - `/usr/bin/forge` is a small launcher
  - the desktop file goes in `/usr/share/applications/`, the icon in `/usr/share/icons/hicolor/`, and AppStream metadata in `/usr/share/metainfo/`
- **The module list is computed, not hand-kept.** `scripts/forge_deb_files.py` finds the closure of imports from `forge_gtk`'s entry point. A test then runs `forge --smoke` from a tree holding only those files, with PySide6 poisoned, so the .deb can never need Qt.
- **Depends:**
  - `python3 (>= 3.12)`, `python3-gi`
  - `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-webkit-6.0`, `gir1.2-vte-3.91`
  - `git`

  All four GTK packages exist on Ubuntu 24.04 (checked with `apt-cache policy` today: GTK 4.14.5, libadwaita 1.5.0, WebKitGTK 2.52.6, VTE 0.76.0). Ubuntu 26.04 and Debian 12/13 aren't checked; G9 confirms them on the bench. Godot itself isn't a dependency: Forge's versions panel downloads it.
- **Build:** `scripts/make-forge-deb.sh`, with `dpkg-deb` from a staged tree. No debhelper at first, and no root needed (`fakeroot` if it's there, otherwise `--root-owner-group`). Then `lintian` on the result where it's installed.
- **AppImage comes later**, once the .deb has run on the bench, as the cross-distribution fallback. It isn't planned in detail here. Flatpak isn't primary (the decision of 2026-12-15).

## 8. What the human is asked to approve or decide

1. **This plan,** M1's order (G0–G9), and the Path A switch limits in §4.
2. **The new dependencies:**
   - for Forge: `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-webkit-6.0`, `gir1.2-vte-3.91`, and the CodeMirror packages (MIT) inside the checked-in bundle
   - for developers only: Node.js LTS and esbuild, to rebuild the bundle
3. **One sudo command in WSL,** so agents can iterate on WSLg: `sudo apt install gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-vte-3.91 gir1.2-gtksource-5`. GtkSourceView is included so Path A can be tried in the trial if needed.
4. **The trial (G0) runs on the test bench.** Will you run the measurement script there, or can an agent reach the bench?
5. **The package name, command, application id and icon** proposed in §7.
6. **The partner's daily multi-cursor and folding actions,** still wanted for G7's tests (requested 2026-12-15).

## 9. Size, roughly

In focused agent-weeks, with review:

| Steps | Weeks |
|---|---|
| G0 trial | 0.5 |
| G1 bundle, GDScript mode, folding service | 1 |
| G2 the surface over the web view, with tests | 1–1.5 |
| G3 the shell | 1–1.5 |
| G4 language features | 0.5–1 |
| G5 running and debugging | 1–1.5 |
| G6 terminal | 0.5 |
| G7 palette and keys | 0.5 |
| G8 Godot versions panel | 0.5 |
| G9 bench check and the .deb | 0.5–1 |
| **M1 total** | **about 6–9 weeks** |
| M2 (Git, search, settings, problems and outline) | about 2–3 more |

This is in line with the reality check's Path B estimate. The core work it assumed is now done.
