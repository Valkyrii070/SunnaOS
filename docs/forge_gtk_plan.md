# Forge GTK window plan (Path B)

Status: **approved 2026-12-15, with four conditions, all written into this plan:**
1. the trial's pass limits are written down before it runs (§4)
2. a real Godot 4 GDScript file is checked for colouring parity (§2.5, §4.2)
3. the daily shortcuts and emoji/CJK input are tested by name (§4.1)
4. the GTK package names are checked on Debian as well as Ubuntu (§7.1)

Only G0, the trial, may start. M1 starts after the human has read the trial's written results. The human's answers to §8 are in §8.

The plan builds on:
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

**It starts with a three-day trial.** You run it on the test bench, and it writes its results to a file. It covers:
- memory, start-up and typing speed, each against a limit written down before the trial was built
- the everyday shortcuts: palette, next occurrence, comment, switch tab, save
- emoji and Chinese/Japanese typing
- the screen reader
- whether a real Godot 4 script is coloured as Forge colours it today

If the shortcuts or the typing fail, or another limit fails and can't be fixed, we switch to GNOME's own code view (Path A) before building on the web view. Because the core no longer depends on any window, that switch would only replace the editor piece.

**It ships as a .deb for Ubuntu and Debian.** The first full check is on the test bench: open a Godot project, edit, complete, stop at a breakpoint, run a scene and save.

Rough size: about 6–9 weeks to the first milestone, and about 2–3 more to cover the whole bar.

---

## 1. What lands first, and what waits

**Milestone 1 (M1): a usable session.** Each line below is one reviewable step, in this order.

| Step | What | Done when |
|---|---|---|
| G0 | **Trial** (2–3 days): a bare `Adw.ApplicationWindow` with two tabs and one `WebKit.WebView` running the CodeMirror bundle, with a first GDScript mode and stubs for the global keys. No Forge features yet. Agents build the kit in WSLg; the human runs it on the bench | `trial-results.md` holds a number or a pass/fail for every row T1–T10 in §4, and the human has read it |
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
- **Parity is checked in the trial, not assumed** (condition 2).
  - No VS Code grammar for GDScript is bundled (`apps/data/grammars/` has none), so today's colours come from `CodeStyler`'s own rules (`forge_qml/code_styling.py`) and the `languages.py` keyword list.
  - That list still carries Godot 3 words (`export`, `onready`, `tool`, `master`, `puppet`, `remote`, `yield`). In Godot 4 these are annotations (`@export`, `@onready`, `@tool`, `@rpc`) or gone. So "parity" means the same colour classes as Forge today. Where today's rules are wrong for Godot 4, the trial lists that as a gap; it doesn't copy it.
  - The sample file and the comparison are in §4.2.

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

**The limits below were written down on 2026-12-15, before the trial was built or run** (condition 1). They don't change after the results are in. "Feels fine" is not a result: each row is either a number against its limit or a named pass/fail with what was seen.

**Who runs it, and where:**
- **The human runs the trial on the test bench**, a real Ubuntu or Debian install with GNOME on Wayland, the target.
- **Agents build and iterate on the trial kit in WSLg.** WSLg numbers are only for development. They aren't results.
- No SSH to the bench. The kit is one folder with one command (`python3 forge_trial.py --all`). It writes `trial-results.md` and `trial-results.json`, and the human sends both back.
- The frozen QML Forge, run from source on the same files, is measured too where it can be, as a reference. Its numbers don't change the limits.

| # | Measure | How | Limit for Path B |
|---|---|---|---|
| T1 | Start to editable text, cold (first launch after boot) | From process start to the page's `ready`, then the first `attach` painted. Timed by the kit | ≤ 3.0 s |
| T2 | Start to editable text, warm | The same, median of 5 runs | ≤ 1.5 s |
| T3 | Keystroke to paint, 5,000-line GDScript file, typing in the middle | 500 synthetic keystrokes. Each is timed from GTK's key-event timestamp to the next frame the `Gdk.FrameClock` reports after the page's change. A second in-page number (keydown to `requestAnimationFrame`) is recorded to show where the time goes | p95 ≤ 16 ms, p99 ≤ 33 ms |
| T4 | Memory, one window, 20 open GDScript files of 5,000 lines each, after 2 minutes idle | RSS summed over the Python process and every WebKit child process (`/proc/<pid>/status`, PSS too where readable) | ≤ 350 MB |
| T5 | Message round trip | `wants` → `answer` with 200 items from a stand-in, item list painted. 200 trials | p95 ≤ 30 ms |
| T6 | Tab switch (`setState` swap between two 5,000-line files) | 100 switches, to the first frame painted | p95 ≤ 50 ms |
| T7 | The daily shortcuts (§4.1) | Each pressed by hand with focus in the editor; the kit logs which action ran | All six reach their action. **Any one swallowed or doubled by WebKitGTK is a Path A trigger** |
| T8 | Emoji and CJK input (§4.1) | By hand, through GNOME's own input | All four cases commit exactly the right characters, with the in-progress text shown at the cursor. **A failure is a Path A trigger** |
| T9 | Screen reader (Orca) | By hand (§4.1) | Orca reads the current line when moving up and down, and the character when moving left and right |
| T10 | GDScript colouring (§4.2) | The kit compares colour classes on the sample file | No differences from today's Forge, apart from the Godot 4 gaps listed in the results |

**The kit** is `apps/forge_gtk/trial/` (reviewed and on `dev` 2026-12-20). WSLg runs of it are development only: WSLg draws in software, so its T4–T6 numbers say nothing about the bench. T4's verdict is the summed RSS, as written above; the results always show PSS beside it, because summed RSS counts libraries shared between the processes more than once.

**If T7 or T8 fails, the trial stops there** and the Path A decision goes to the human at once.

**For any other failure:** if it can't be fixed within the trial, switch to Path A (GtkSourceView 5, `gir1.2-gtksource-5`, 5.12 on Ubuntu 24.04). The human decides, from the written measurements.

### 4.1 The hand checks (T7–T9)

The kit shows one step at a time and records the answer (seen / not seen, plus a note) in the results.

**The trial window has two tabs** (`player.gd` from §4.2 and a second GDScript file) and a stub for each global action that only logs that it ran.

| Key | Expected | Whose key |
|---|---|---|
| Ctrl+Shift+P | The palette stub opens | Global: posted from the page as `command` |
| Ctrl+D | The next occurrence of the word is added as a second cursor | CodeMirror (`selectNextOccurrence`) |
| Ctrl+/ | The line is commented with `# `, and uncommented on the second press | CodeMirror (`toggleComment`, GDScript's `#`) |
| Ctrl+Tab | The other tab comes to the front (Ctrl+Shift+Tab goes back) | Global: `Adw.TabView` |
| Ctrl+S | The save stub logs `flush`, then `flushed` with the version after the last keystroke | Global, through `flush` (§2.3) |
| Escape after Ctrl+D | Back to one cursor | CodeMirror |

Each key is pressed twice: once right after clicking into the text, and once after Ctrl+Tab has moved focus back into the page. Keys are tested on the bench's own keyboard layout, and the layout is written in the results (Ctrl+/ moves on some layouts).

**Input:**
1. An emoji from GNOME's emoji picker (Ctrl+. or Super+.): 😀 is inserted, and one Backspace removes the whole emoji.
2. An emoji with a skin tone or a family (a joined sequence, e.g. 👩‍👩‍👧): inserted whole, and the core's copy matches the page's after the change.
3. Chinese through IBus pinyin (`ibus-libpinyin`): type `nihao`, see the in-progress text underlined at the cursor, choose 你好, and exactly 你好 is committed. Escape while composing leaves nothing behind.
4. Japanese through IBus Mozc or Anthy: `nihongo` → 日本語, the same checks.

After each case the kit compares the core's copy with a page `snapshot`. They must match.

**Orca:** Super+Alt+S turns it on. Moving with the arrow keys through three lines and along one line, Orca reads the line and then each character. A note records anything it reads wrongly, such as line numbers or fold arrows read as text.

### 4.2 The GDScript sample and the colouring check (T10)

The kit carries `player.gd`, a real Godot 4 script written for the trial. It has at least:
- `extends CharacterBody2D`, `class_name Player`, and a `## doc comment`
- `@export var speed: float = 200.0`, `@export_range(0, 100) var health := 100`, `@onready var sprite: Sprite2D = $Sprite2D`, `@onready var hud := %Hud`
- `signal died(reason: String)`, `enum State { IDLE, RUN }`, `const MAX := 3`
- typed functions: `func take_damage(amount: int) -> void:`, `static func make() -> Player:`, and `super()`
- `await get_tree().create_timer(0.5).timeout`, `await died`
- lambdas (`func(x): return x * 2`), `match` with patterns, and `is`/`as`
- typed arrays and dictionaries: `var items: Array[Node] = []`, `Dictionary[String, int]`
- strings with `#` inside them (`"# not a comment"`), `&"StringName"`, `^"Node/Path"`, an `r"raw\string"`, a `"""multi-line string"""`
- comments after code, and `#` comments inside an indented block in a `#region`/`#endregion`
- numbers: `0x1F`, `0b1010`, `1_000_000`, `1e-3`

GDScript has no block comments, so "nested comments" here means a `#` inside strings, comments after code, and doc comments.

**The check:**
- Today's colour classes come from running Forge's own `CodeStyler` rules over the file, offscreen, in the existing Qt venv. The result is a list of `(line, start, end, class)`.
- The page's classes come from the CodeMirror mode on the same file.
- The kit prints every span where they differ.
- Each difference is either fixed in the mode before the trial ends, or listed as a **Godot 4 gap in today's rules**. Examples: `@export_range`, `$NodePath`, `%Unique`, and `&"…"`/`^"…"` strings, if today's rules miss them.
- The gap list goes into the results. Deciding whether to fix those gaps in the QML Forge too is a separate question for later.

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
  - **WSLg** for quick iteration: GTK 4 and WebKit run there with software rendering. The `gir1.2-*` packages aren't installed in WSL yet. Installing them needs sudo, and agents don't get sudo, so the human runs the one command in §8 once.
  - **CI:** a later job installs the packages on the GitHub runner and runs the smoke and surface tests under a headless Wayland compositor (`weston --backend=headless`). That is ARCHITECT work in G2, and its feasibility is to be confirmed there.
  - **The test bench** (Ubuntu or Debian with GNOME, real GPU, Wayland) is the real target. The trial measurements and every end-to-end check run there. The human runs them, and agents don't connect to it.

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

- **Name and identity (the human's decision, 2026-12-15):**
  - package `forge`, command `forge`, lowercase, matching the desktop file
  - application id `org.huginn.Forge` (internal names stay `huginn`, as AGENTS.md says)
  - desktop file `org.huginn.Forge.desktop`, shown as "Forge"
  - icon: Forge's existing icon, today `config/overlay/usr/share/icons/hicolor/{48x48,64x64,128x128,256x256}/apps/huginn-code.png` and `scalable/apps/huginn-code.svg`, installed by the .deb as `org.huginn.Forge.{png,svg}`. The files are copied at package time, not moved, so the Sunna image keeps its names.
  - **Known name clash, checked 2026-12-15 on Ubuntu 24.04:**
    - No binary package called `forge` exists there (`apt-cache policy forge`: no candidate), so a local `forge` .deb installs cleanly.
    - But the archive has a **source** package called `forge`: ArrayFire's graphics library (`forge-doc`, https://github.com/arrayfire/forge). So our package could never enter Debian or Ubuntu under that name. For a .deb we hand out ourselves, that doesn't matter.
    - Other tools also install a `forge` command in people's home folders (for example Foundry's, in `~/.foundry/bin`). Where that comes first on the PATH, it wins over `/usr/bin/forge`.
    - Neither is a blocker. They're named here so the choice is made knowingly.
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

  All four GTK packages exist on Ubuntu 24.04 (checked with `apt-cache policy` today: GTK 4.14.5, libadwaita 1.5.0, WebKitGTK 2.52.6, VTE 0.76.0). Ubuntu 26.04 and Debian aren't checked yet; §7.1 says how. Godot itself isn't a dependency: Forge's versions panel downloads it.
- **Build:** `scripts/make-forge-deb.sh`, with `dpkg-deb` from a staged tree. No debhelper at first, and no root needed (`fakeroot` if it's there, otherwise `--root-owner-group`). Then `lintian` on the result where it's installed.
- **AppImage comes later**, once the .deb has run on the bench, as the cross-distribution fallback. It isn't planned in detail here. Flatpak isn't primary (the decision of 2026-12-15).

### 7.1 Checking the package names on Debian (condition 4)

**The fallbacks in condition 4 can't stand in for the GTK 4 packages:**
- `gir1.2-webkit2-4.1` is WebKitGTK for **GTK 3**.
- `gir1.2-vte-2.91` is VTE for **GTK 3**.

A GTK 4 window can't load either. If `gir1.2-webkit-6.0` or `gir1.2-vte-3.91` is missing on a target, that target isn't supported. Renaming the dependency doesn't help. This comes from the API versions' names: WebKitGTK 4.0/4.1 is GTK 3, 6.0 is GTK 4; VTE 2.91 is GTK 3, 3.91 is GTK 4. It is checked by the bench command below, not taken on trust.

**libadwaita's version matters as much as its name.**
- The palette and settings use `Adw.Dialog` and `Adw.PreferencesDialog`, which arrived in libadwaita 1.5.
- Ubuntu 24.04 has 1.5.0.
- Debian 12 is expected to have only 1.2, and Debian 13 1.7. That expectation hasn't been checked.
- If the bench shows Debian 12 below 1.5, the .deb needs `libadwaita-1-0 (>= 1.5)` and supports Debian 13 and later only. Otherwise those two dialogs would need replacing with older widgets. That choice is the human's.

**The one command, run once on the bench as the trial's first step.** The kit runs it itself and puts its output into the results:

```sh
. /etc/os-release; echo "$PRETTY_NAME"; apt-cache policy gir1.2-gtk-4.0 gir1.2-adw-1 libadwaita-1-0 gir1.2-webkit-6.0 gir1.2-vte-3.91 gir1.2-gtksource-5 python3-gi ibus-libpinyin ibus-mozc orca fonts-noto-color-emoji fonts-noto-cjk | grep -E '^[a-z0-9]|Installed|Candidate'
```

The kit also refuses to start the measurements if any of the four GTK typelibs fails to load through `gi.require_version`, and it says which one.

## 8. The human's decisions (2026-12-15)

1. **The plan is approved,** with the four conditions now in §2.5, §4, §4.1, §4.2 and §7.1. The trial runs first, and its written results come back before M1 is committed to.
2. **The new dependencies are approved:**
   - for Forge: `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-webkit-6.0`, `gir1.2-vte-3.91`, and the CodeMirror packages (MIT) inside the checked-in bundle
   - for developers only: Node.js LTS and esbuild, to rebuild the bundle
3. **Sudo:** agents don't get sudo. The human runs one command, once, in WSL. Everything WSLg iteration and the trial kit need is in it:
   ```sh
   sudo apt install -y gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-vte-3.91 gir1.2-gtksource-5 fonts-noto-color-emoji fonts-noto-cjk weston
   ```
   What each part is for:
   - GtkSourceView: so Path A can be tried if the trial fails.
   - The two font packages: so emoji and CJK text draw in WSLg.
   - `weston`: the headless compositor for the GTK smoke test (§5).

   Input methods and Orca are tested only on the bench, so they aren't in this command.
4. **The trial runs on the test bench, by the human.** Agents iterate in WSLg. No SSH to the bench.
5. **Naming:** package and command `forge`, and Forge's existing icon (§7).
6. **The partner's multi-cursor and folding list** is still to come. It no longer blocks anything: when it arrives, it becomes G7 tests.

**Carried forward, unchanged:**
- The named gaps stay recorded as gaps, not blockers: C/C++ debugging, Steam Deck, remote, containers, Unreal, extensions.
- Round 7's intermittent failure is watched. If it comes back in a full run, it becomes a backlog item.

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
