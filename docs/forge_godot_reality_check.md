# Forge: Godot reality check

The gate the human set on 2026-12-15, before any core split, GTK frontend, editor, attach work or packaging (see `docs/forge_bar.md`, "Decisions"). Today's Forge (the frozen QML Forge on `dev`) was run against a **real Godot 4 editor** for the first time, not against a stand-in.

Snapshot tested: `dev` at aadbd38 (Forge's code is unchanged since 0172fab). No repository code was changed for this check.

## In plain English

We pointed today's Forge at a real Godot 4.8 editor, with a GUI, and tried every Godot item on the bar.

**What works:**
- **Code help.** Completion, diagnostics, hover and go-to-definition all work.
- **Debugging.** Forge stops at breakpoints and shows the call stack and the variables. Stepping and watches work, and a breakpoint added while the game is running is hit.
- **Running.** Running the whole project works, and running a single scene works most of the time.
- **Godot versions.** Godot Manager downloads and checks real Godot versions, and Forge picks the right one for a project.
- **Attaching.** Attaching the debugger to a game that is already running also works, which we didn't expect. Forge's existing debugger can do it, but nothing in Forge's window offers it yet, and Godot has conditions for it (below).

**What's wrong:**
- **Stop while paused.** Pressing Stop while the game is paused at a breakpoint leaves the game running. Forge can't reach it after that.
- **Scene runs that end at once.** Twice, "run this scene" started the game but Forge's session ended at once, also leaving the game running out of Forge's reach.
- **Objects can't be opened.** In the variables list, objects show as a number you can't open.
- **Version mismatch.** Forge's first-day checklist names a different Godot version from the one it actually runs.

**Not tested.** This was on Windows' Linux layer (WSL) with software graphics, not on the test PC, not on a real graphics card, and not on a studio-sized project. Forge's buttons were not clicked by a person: the same functions the buttons call were called by a script.

---

## What was tested, and how

**The setup.**
- **Machine.** Windows 11 with WSL2, Ubuntu 24.04.5. WSLg provides the Wayland and X display.
- **Graphics.** Software OpenGL (Mesa llvmpipe, no GPU).
- **Forge's environment.** Python 3.12.3 and PySide6 6.12.1 (the repo's WSL venv, AGENTS.md §3).
- **Godot.** Official Godot **4.8-stable**, the newest release, downloaded from GitHub and checked against the release's `SHA512-SUMS.txt`.
- **The editor.** It ran **with its GUI** on the WSLg display: `--editor --path . --rendering-driver opengl3`. That is the real editor, not `--headless`. Its LSP listened on 127.0.0.1:6005, its DAP on 6006 and its debug server on 6007.

**The project.** A small Godot 4 project, `~/forge-check/sample` (in WSL, outside the repo). It has:
- a `class_name Player` script with `take_damage()`
- a `main.tscn` scene whose script calls it, then ticks once a second for ever (something to attach to)
- a Git repository

**How Forge was driven.** Forge's unchanged backend was used: `huginn_code.Code`, `huginn_debug.Debugger`, `huginn_build.Builder` and `huginn_godot.GodotManager`, imported straight from the worktree.
- Small driver scripts (kept in `~/forge-check`, not committed) call the same slots Forge's window calls: `openFile`, `complete`, `hover`, `definition`, `toggleBreakpoint`, `debugGame`, `stepOver`, `addWatch`, `stop`, `Builder.run`, `GodotManager.install`.
- Where Forge asks a question, the driver gives the window's "yes": the language-server trust question, and "Godot runs this project's code".
- The real QML window was also opened on the WSLg display with the project (`huginn_app.py code … --shot`). Its status bar showed "GDScript · Godot", connected to the real editor, with the breakpoint dot in the gutter and Git status in the status bar.
- Forge's settings and state went to a throwaway folder (`XDG_*_HOME`). Godot Manager ran with a throwaway `HOME`. No bytecode was written into the repo.

## Results by item

| Item | Result | Evidence |
|---|---|---|
| **a. LSP: completion** | **Works** | Forge connected through `huginn_lsp_tcp.py 127.0.0.1 6005` (status "Godot"). After `player.`, 67 suggestions came back, including `take_damage(…)` and `health` (inherited `Object` members too). The order they are shown in the window wasn't checked |
| a. Diagnostics | **Works**, on unsaved text | A type error and an unknown call typed into `main.gd` (not saved) came back as 3 errors and 1 warning, each on the right line: "Cannot assign a value of type "String" as "int"", "Function "undefined_call()" not found in base self", and an unused variable |
| a. Hover | **Works** | On `take_damage`: `func take_damage(amount: int) -> int`, "Defined in res://player.gd" |
| a. Go-to-definition | **Works** | It jumped to `player.gd` line 7 (0-based 6), column 6, opening it in a tab |
| a. Server capabilities | — | Godot 4.8 offers completion, declaration, definition, highlight, links, on-type formatting, symbols, hover, references, rename and signature help. **Not offered:** semantic tokens, inlay hints, folding ranges, formatting, code actions. Forge's colouring of GDScript is its own (TextMate/rules), and its folding comes from indentation, not from Godot. References, rename and signature help weren't tried |
| **b. DAP: set and hit a breakpoint** | **Works** | Breakpoint at `player.gd:8` (shown 1-based). F5's "the game in Godot" (`debugGame("godot")`) launched the main scene through the editor and stopped there: "Paused at a breakpoint" |
| b. Call stack | **Works** | `take_damage` (player.gd:8) ← `_ready` (main.gd:9). Selecting the caller frame showed its locals (`result`) |
| b. Variables | **Works, with a gap** | Locals: `amount = 3`, `left = <null>`, then `left = 7` after a step. Members open: `ticks`, `elapsed`. **Gap:** objects (`self`, `player`) show only as `<EncodedObjectAsID#…>` and can't be opened |
| b. Step | **Works** | Step over moved from line 8 to line 9 |
| b. Watch | **Works** | `health` → 10, `amount * 2` → 6. In another session `player.health` → 7, `ticks` → 25 |
| b. Breakpoint added while running | **Works** | Set in `tick()` while the game ran: hit within a second |
| b. Stop | **Works when running, fails when paused** | Stop while the game runs: the game ends (1 of 1). **Stop while paused at a breakpoint: the game keeps running**, invisible to Forge (3 of 3: the process was still there afterwards) |
| **c. Run the project** | **Works** | The build task `godot:run` (`godot --path .`) ran the game; its output ("tick 1 …") showed in the Build panel; Stop ended it. Forge asked first, once, for Godot to run the project's code |
| c. Run a scene | **Works most of the time** | "Debug › This Scene in Godot" (`debugGame("godot-scene")`, `res://main.tscn`): 3 of 5 launches worked. Two hit the breakpoint; one had no breakpoint set, and ran with its output in the console until stopped. The editor replaced any earlier game. **2 of 5 ended at once** with "The program finished (exit code 0)", while the game kept running out of Forge's reach. Both came just after an earlier game had been stopped while paused, or killed. The likeliest cause is the editor's `exited` for the old game reaching the new session. **Not proven**; it didn't repeat on demand. Running a scene without the debugger doesn't exist as a task |
| **d. Attach to a running game** | **Possible with Forge's existing debugger; no way to do it from the window** | See below |
| **e. Godot Manager** | **Works** | Its backend listed 25 stable releases from Godot's archive. It downloaded and checked **4.8** and **4.7.2** (real 138 MB binaries; `--version` answered), and wrote `~/.local/bin/godot` and `godot4` links to the default. Remove worked, and the version's folder went. With 4.7.2 as the default, Forge still ran the 4.8 project with **4.8** (`huginn_build.godot_command`). **Mismatch:** Forge's first-day checklist (`huginn_code_studio.godot_found`) said "Godot 4.7.2 from Godot Manager" at the same time. Godot Manager's own window wasn't opened |

### d. Attach, in detail

Forge has no attach for Godot: its Attach sheet offers Python (debugpy) and native (GDB) only (`huginn_debug.attach_for`). Its own debugger was given a DAP `attach` request in place of `launch`, through the same bridge it uses for Godot (`Debugger.start(argv, {"type": "godot", "request": "attach", …}, …, "attach")`). The four cases:

1. **A game the editor started, still running** (the leftover from a failed scene run): **attached.** The breakpoint in `tick()` was hit, with stack, Members open (`ticks = 92`), watch `player.health = 7`, and step. Detaching left the game running, as an attach should.
2. **A game started on its own, with no link to the editor:** refused with "Couldn't attach: not_running". Godot's editor answers an attach only while a game is connected to its debugger.
3. **A game started on its own with `--remote-debug tcp://127.0.0.1:6007`, after the editor's Debug › "Keep Debug Server Open" was turned on:**
   - The setting is stored as `[debug_options] server_keep_open=true` in the project's `.godot/editor/project_metadata.cfg`, read when the editor starts.
   - The game connected to the editor (port 6007), **but it starts paused**: nothing ran until a `continue` was sent.
   - Forge's attach was accepted, but it saw nothing while the game sat paused.
4. **The same game, after one `continue`:** **attached.** The breakpoint in `tick()` was hit, with stack, members, watches and step. Detaching left the game running.

So the attach workflow the decisions ask for (find the process, connect over DAP, breakpoints, stepping, watch and call stack, disconnect) can be built on what exists. What's missing:
- the window's way in (which running game, through which editor)
- making sure the game is connected to the editor's debugger (started by the editor, or with `--remote-debug` and the server kept open)
- the first `continue` for a game that starts paused
- the conditions explained to the person when attach is refused

The detection of Godot game processes wasn't built or tried.

## Findings to fix (none fixed: this check changed no code)

1. **Stop while paused at a breakpoint leaves the game running** (3 of 3). Forge says "Stopped." and forgets it; the game is still there, paused. Stop while running is fine. This hits a full workday directly.
2. **Run a scene sometimes ends at once** ("The program finished (exit code 0)") while the game keeps running, out of reach (2 of 5). It may come from finding 1's leftover game. Conditions not pinned down.
3. **Objects can't be opened in Variables** (`<EncodedObjectAsID#…>`). Godot's own debugger shows their properties. Whether Godot 4.8's DAP gives a way to open them wasn't checked.
4. **No way to attach from the window.** See d. The debugger underneath works.
5. **The first-day checklist names the default Godot (4.7.2) while the project runs on 4.8.** Two pieces of code answer "which Godot" differently.
6. **Breakpoints stay in Godot's editor after Forge's session ends.** A later DAP launch by another client was told about `main.gd:21`, which Forge had set and turned off. Minor; seen once.

## Not tested, and what relied on what

- **No stand-ins:** every Godot result above came from the real Godot 4.8 editor, with its GUI.
- **No person clicked Forge's buttons.** The backend calls the buttons make were made by scripts. The window's popups, panels and keys were not exercised against the real editor. Only one window was opened, for a picture.
- **Not real hardware.** WSLg on Windows, with software OpenGL. Not the test PC, a real GPU, Ubuntu 26.04 or the Sunna image.
- **Not a studio-sized project, and not a full workday.** The project has two scripts and one scene.
- **Not tried:**
  - Godot 3; Godot .NET and C# (netcoredbg)
  - references, rename, signature help
  - exceptions and conditional breakpoints against Godot
  - Godot Manager's window and export templates
  - a GDScript project with addons or `@tool` scripts
  - Git and the terminal (not part of this check; Git was tested against real repositories before, notes.md:586-595)
- **One thing came from the scripts, not Forge.** Ending a driver without Forge's normal quit (`leaving()`) printed a "Signal source has been deleted" traceback. The real app always calls `leaving()` on quit, so this isn't counted as a Forge fault.

To run it again: install Godot 4.x, open a project in the Godot editor (`--editor --path <project>`), and use the scripts in `~/forge-check` (WSL): `drive_lsp.py`, `drive_dap.py`, `drive_relaunch.py`, `drive_scene.py`, `drive_attach.py`, `drive_manager.py`, `dap_probe.py`. They take the worktree's `apps/` folder as their argument (through `run.sh`).

## After the check: the editor surface, three paths (for the human to choose)

The decisions say the choice waits for this check, and that multi-cursor and folding are bar items. Nothing here picks one. The estimates are rough focused agent-weeks, with review, for the GTK frontend's text surface and what hangs on it (completion, hover, diagnostics, breakpoint gutter, stopped line, highlighting, multi-cursor, folding). They are on top of the core work in `docs/forge_core_audit.md` §g, phases 1–4 (about 5.5–9 weeks), which doesn't change.

**What the check changes in the estimate.** Phase 0 shrinks. LSP, DAP, run project and Godot versions work against a real editor, and attach works underneath. What's left of phase 0:
- findings 1, 2, 3 and 5 (about 1 week)
- the attach workflow: the window's way in, finding the game, connecting, the first continue, and explaining refusals (about 1 week)

So phase 0 is now about **2 weeks of fixes**. It was 1–2 weeks of unknowns before.

| | Path A: GtkSourceView 5, with multi-cursor and folding added in the view | Path B: a GTK window, with WebKitGTK and CodeMirror 6 for the text | Path C: an editor of our own |
|---|---|---|---|
| What it is | GNOME's code view (buffer, undo, search, brackets, indent, snippets, completion and hover providers, gutter marks, minimap). Multiple cursors and folding written by us on top of it | Everything around the text in GTK 4 and libadwaita. The text itself is CodeMirror 6 (MIT) in a WebKitGTK view, spoken to by messages | Our own GTK widget: layout, drawing, input, selection, undo, everything |
| Multi-cursor | **To build.** As far as known GtkSourceView 5 has none (not checked against the 5.x API in this session). Extra cursors as text marks, drawn by us; typing, deleting and moving at each; one undo step for all (`begin_user_action`); input methods at the main cursor only. About 2–3 weeks | **Built in** (multiple selections, add next occurrence, rectangular selection). Key mapping to Forge's shortcuts: days | To build, with everything else |
| Folding | **To build.** GtkSourceView 5 has no folding (not checked in this session). Hidden text by an invisible tag, gutter arrows, ranges from indentation (Godot's LSP gives none). About 1.5–2 weeks | **Built in** (fold gutter, indentation-based or language-based) | To build |
| Highlighting | TextMate tokens from `huginn_textmate` laid on as text tags, a slice at a time (speed on big files unmeasured), or a `gdscript.lang` | CodeMirror's own (Lezer) or TextMate grammars through a bridge. A GDScript mode needs finding or writing (not checked) | To build |
| Offsets | Characters (as Python counts), so the core is simpler | UTF-16 (as JavaScript counts): the core keeps today's `u16` handling | Ours to choose |
| New dependencies (§6: the ARCHITECT approves) | GTK 4, libadwaita, GtkSourceView 5 | GTK 4, libadwaita, WebKitGTK 6, a vendored CodeMirror bundle (an npm build step, or the built files checked in) | GTK 4, libadwaita |
| Risks | Our multi-cursor work fights the view's own selection and input methods; fold hiding has to agree with breakpoints, diagnostics and search | Two languages and a message bridge for every keypress feature; WebKit's memory and start-up time; shortcuts crossing the web-view boundary; matching libadwaita's look; headless tests need WebKit too | Months: text layout, input methods, accessibility and bidirectional text are each large |
| Text surface plus its features, rough | **7–11 weeks** (the GtkSourceView MVP of 4–6, plus 3.5–5 for multi-cursor and folding) | **5–8 weeks** (bridge and LSP hooks 2–3, bundling 0.5–1, the rest of the MVP around it) | **4–6 months or more.** Included only for completeness, not recommended |

**Total to a GTK Forge meeting the bar,** phases 0–5, rough:
- A: about 14.5–22 weeks
- B: about 12.5–19 weeks
- C: about 6–8 months or more

**Needed before the estimate can be tightened:** the partner's exact daily multi-cursor and folding actions. For example:
- Ctrl+D through the next occurrences
- Alt+click for extra cursors
- column selection with the mouse or keys
- select all occurrences
- fold or unfold the block at the cursor, fold all, fold one level
- folds remembered per file
- folding comments or regions (`#region`)

## Re-test after fixes (2026-12-15)

Forge stayed connected through ten scene launches and stopped all ten games while paused. Opening player showed health = 7. Forge also joined games started in two different ways, and both kept running after detach. These checks used the same small sample, Godot 4.8 GUI on WSLg with software OpenGL, and scripted calls to the window’s backend.

- **Stop.** With the old shutdown code, one of five paused games survived (the driver ignored early exit events to isolate Stop). Keeping the bridge open gave a successful disconnect reply followed by exited and terminated, without a continue. The old code killed the bridge as soon as the request reached its input pipe. With the fix, 10/10 disconnect replies arrived and 10/10 game processes were gone at the one-second check.
- **Scenes.** Before the fix, the trace showed configurationDone, exited, terminated, process and a successful launch reply in that order, with the new game still alive. The exit had no game ID, so its origin is uncertain. Forge now ignores those early exits until the new launch is acknowledged, announced or paused. With main.tscn selected each time, 10/10 reached tick at line 21. None of those ten traces included an early exit. A regression test replays the observed ordering.
- **Objects.** The earlier claim that these had no children was mistaken. Godot returned references 7 and 8 for self and player. Opening them returned categories. Forge opens Members automatically, exposing ticks and health. Evaluating player.health also returned 7. No property evaluation is needed for expansion.
- **Checklist.** Tested the real version selector with a simulated installed inventory and default of 4.7.2. The 4.8 project showed 4.8 and matched Run. No downloads repeated.
- **Attach.** Both the editor-launched game and a hand-started game with remote debugging and the server kept open were detected. Both hit tick, showed the stack, returned 7 for the player.health watch, stepped and survived detach (2/2). The hand-started game needed one Continue, now available with F5. With no game connected the editor refused and Forge explained how to connect. The editor selects the game, so detected process IDs are informational.
- **Limits.** No manual clicks, full workday, studio project, hardware GPU, other Godot versions, fresh Manager install, LSP retest or standalone Build run in this pass. No claim about clearing persistent breakpoints in the editor.

## Breakpoints and objects with the debug server kept open (2026-12-15)

Forge now shows the pause when a scene hits a breakpoint with **Keep Debug Server Open** on or off. Opening `player` first shows `health = 7` and leaves `self` closed. These checks used the Godot 4.8 editor on WSLg, software OpenGL and the sample above. Scripts drove the window backend.

- **176.** Both traces showed Godot accepting `setBreakpoints` and `configurationDone`. With the server kept open, the first launch also sent `exited`, `terminated`, `process`, then the launch reply. The game paused at line 21 according to `stackTrace`, but no `stopped` arrived. [Godot clears its breakpoint IDs on debugger stop and needs a matching ID to report the hit](https://github.com/godotengine/godot/blob/4.8-stable/editor/debugger/debug_adapter/debug_adapter_protocol.cpp#L962-L1022). Forge now resends breakpoints once on the new process after an early exit. All 10 fresh editors with the setting on reproduced that event order and reported the hit. With it off, 10/10 launches also hit. Stop closed all 20 paused games. Both the editor-launched and hand-started games hit, stepped and kept running after detach (2/2).
- **177.** With Forge bypassed, Godot timed out on a direct `variables` request for `player` (8). Requesting `self` (7) first returned the fields. An editor plugin selecting the same rows in Godot's debugger also saw health only after selecting self first. Forge requests the owner in the background. If Godot still fails, Forge explains and leaves the row available to retry. Four player-first and four self-first trials across both settings showed health 7 in Variables and Watch. No other project or Godot version was checked in this pass.
