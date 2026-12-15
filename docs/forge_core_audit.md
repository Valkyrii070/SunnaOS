# Forge core-separation audit

"Forge acceptance bar (Godot IDE): my partner can open a real studio Godot project, edit GDScript with working completion, diagnostics, hover, go-to-definition, set and hit breakpoints, inspect variables and call stack, run a scene, run the project, attach the debugger, use Git, use the terminal, and manage Godot versions — for a full workday without opening VS Code."

Snapshot audited: dev at 0172fab11f62f8ad0dcf4add759afa6bd02682c8 (checked with `git rev-parse HEAD` in the audit worktree, branch `kepler/forge-core-audit`).

## How far Forge is from the bar today

Forge has code for every item except one: it can't attach the debugger to a Godot game that is already running. The deeper problem is that none of the Godot items has been tried against a real Godot 4 editor. The notes record tests against stand-ins, or against Godot 4.7.2 running headless in a test sandbox. Nothing has run on real hardware or in a VM with a real Godot editor.

| Bar item | Today | What does it | What the core/GTK split means |
|---|---|---|---|
| Open a real studio Godot project | Code exists. Not tried on a real studio-sized project. `code_big_check.py` exists but isn't in CI | `Code.openFolder` (`apps/huginn_code.py:2541`), `_build_tree` (:2655), `list_files` (:1702, capped by `LIST_LIMIT` = 30000 at :55), `QFileSystemWatcher` (:2027). Studio first-day setup: `huginn_code_studio.StudioSetup` (`apps/huginn_code_studio.py:172`) | The project model and file listing move to the core almost as they are. The watcher needs a new backend (Gio.FileMonitor). The tree is rewritten (Gtk.ListView with TreeListModel) |
| GDScript completion | Code exists. **Not tried against a real Godot editor** (docs/notes.md:1185). The generic LSP path was tested only with real pylsp (notes.md:589-598) | `LANGS["GDScript"]` runs `huginn_lsp_tcp.py 127.0.0.1 6005` (`huginn_code.py:91-93`). That bridge (`apps/huginn_lsp_tcp.py`) carries stdio to Godot's editor LSP on port 6005, or to a headless Godot that `--start` launches for a trusted project (`huginn_code.py:6125-6199`; notes.md:5994). Godot 3 uses port 6008 (:6132). The client is `LspClient(QObject)` on `QProcess` (:911). The popup and filtering are QML (`apps/qml/Code.qml:2125-2164`, 2874-2907) | The client moves to the core once `QProcess` is replaced. The popup becomes a GtkSourceView completion provider |
| Diagnostics | Same as completion: code exists, no real-Godot test | `LspClient.diagnostics` signal (:913). Squiggles and gutter dots are QML overlays (Code.qml:2704-2730) | Core keeps the diagnostics. GTK draws them with text tags plus `GtkSourceMark`s |
| Hover | Same: code exists, no real-Godot test | LSP `hover` → `Code.hoverText` signal (:1941). Tip at Code.qml:3082-3112 | Core keeps the request. GTK uses a `GtkSourceHoverProvider` |
| Go-to-definition | Same: code exists, no real-Godot test | LSP `definition`. Ctrl+click is a `TapHandler` (Code.qml:2786), F12 is in the palette | Core keeps the request. GTK uses a click gesture plus a shortcut |
| Set and hit breakpoints | Code exists. **Tested only with a stand-in for Godot's editor**; notes.md:1313-1317 says "Not tried: Godot 4's real editor". It also needs Godot's editor open with the project | `huginn_debug.godot_for` (`apps/huginn_debug.py:252-267`) bridges the DAP on port 6006 through `huginn_lsp_tcp.py`. `DapClient(QObject)`/`QProcess` (:384), `Debugger(QObject)` (:457). F5 in a .gd/.tscn file → `debugGame` (`huginn_code.py:8434-8435`, 8499). Gutter marks and the breakpoint editor are QML (Code.qml:2662-2703) | The DAP client and breakpoint store move to the core. The gutter becomes a GtkSourceView gutter renderer with marks |
| Inspect variables and call stack | Code exists. Stand-in only for Godot. Real debugpy and GDB sessions were run (notes.md:6014-6018) | `Debugger` frames, rows and watch (huginn_debug.py:457+). Panels at Code.qml:3376-3465 | Core keeps the model. GTK needs a ColumnView with TreeListModel for the variables, and a ListView for the stack |
| Run a scene | Only as a **debug launch** through Godot's editor ("godot-scene", `huginn_code.py:8499-8520`; `huginn_debug.godot_scene`, :238). The build tasks have no plain "run this scene" task; I found only `godot:run` = `--path .` (`apps/huginn_build.py:271`) | Debug launch, stand-in tested | Small core addition (a run-scene task) either way |
| Run the project | Yes: the `godot:run` task (huginn_build.py:271), plus debug launch "godot" | `huginn_build.Builder(QObject)` with `QProcess` (:623), output in the `Lines` QAbstractListModel (:586) | The task list (pure, huginn_build.py:1-585) moves to the core. Builder's process handling is ported. GTK writes a new output view |
| Attach the debugger | **No, not for Godot.** `attach_for` covers only Python (debugpy) and native (GDB) (huginn_debug.py:347-383). Godot is launch-only through the editor (:265). Nothing in notes.md records a Godot attach (only a dev container, :1281). `GameLink` (`apps/huginn_godot_link.py:384`, `--remote-debug`) is the profiler/live-edit link and doesn't stop at breakpoints | — | A gap in the core, independent of toolkit. Godot's DAP "attach" request was not investigated (unchecked) |
| Use Git | Yes. Tested against a real repository (notes.md:586-595, 5225-5237). Sign-in prompts can't appear; Forge tells you to run the command once in the terminal | Pure parsers at `huginn_code.py:1265-1425`. Operations are `Code` methods (:4978-5866, 7223-7300) on threads that report back through `_back`. LFS/Perforce: `apps/huginn_vcs.py` (no Qt) | The parsers move unchanged. The operations move once `_back` and `said` become core events. The Git panel, gutter marks and blame are rewritten |
| Use the terminal | Yes (pyte + pty). Several terminals (notes.md:5016) | `huginn_app_terminal.Shell` (`apps/huginn_app_terminal.py:78`, an ARCHITECT module shared with the Terminal app), handed in from `apps/huginn_app.py:321-322`. Drawn as a ListView of rich-text rows (Code.qml:3477-3514) | **Replaced** by VTE in GTK. Forge's GTK frontend wouldn't use `Shell` at all |
| Manage Godot versions | Through the **separate Godot Manager app** (`apps/huginn_godot.py`, `GodotManager(QObject)` :435, its own QML page). Forge launches it (`huginn_code_studio.py:461-466`) and reads its records (`huginn_godot.installed`, `pick_for`; huginn_build.py:143-149). I found no per-project switching inside Forge (notes.md:5220) | Godot Manager, QML | Godot Manager is a QML app of its own. A GTK Forge has to either keep launching it (and keep the Qt stack installed) or get a GTK version page. Its download and install logic (huginn_godot.py:1-434) has no toolkit, apart from the module-level PySide6 import at :34 |
| A full workday without VS Code | **Not shown.** Forge's suites passed offscreen in a 26.04 test root and in WSL (notes.md:6041-6042, 6305-6308). Nothing in a VM or on hardware, and no language helpers running there. Open backlog items that affect a workday: 108 (a change made just before a save is overwritten), 112 (failed saves say nothing), 125 (any program can take over the game link), 134 (a merged Godot scene can overwrite a newer edit) | — | Mostly verification work, not porting |

## In plain English

Forge is a code editor for Godot games. Today its screen is built with Qt's QML. The human wants the main screen rebuilt with GTK 4 and libadwaita, GNOME's toolkit. To do that, the parts of Forge that think (talking to Godot, Git, the debugger, files, settings) have to be separated from the parts that draw. This audit read Forge's code to see how mixed the two are.

The answer is: quite mixed, but in a fixable way.
- Many helper files contain no Qt at all and could be shared as they are: Git for big studios (Perforce/LFS), Emmet, extensions, syntax colouring rules, remote computers, containers, shipping, budgets and test discovery.
- Several others keep their real logic in plain functions at the top, with a small Qt wrapper at the bottom: the debugger, the build tasks, Godot Manager, notebooks and the AI.
- The big knot is one 8,700-line file. Inside it, one Qt object of about 6,700 lines does almost everything. The text you type also lives in Qt's own text document, which owns undo.
- About a third of the screen file (QML) is logic rather than layout: find and replace, bracket pairing, auto-indent, several cursors at once, snippets and the 166-entry command list.

On the bar the human set: Forge already has code for nearly everything. But completion, breakpoints and running scenes have never been tried with a real Godot editor. Attaching the debugger to a running Godot game doesn't exist yet. Those gaps are there whichever toolkit is used.

The recommendation is to do it in order:
1. Split the big file without changing behaviour.
2. Give the shared core its own small way to run things later and talk to other programs, instead of Qt's.
3. Let the screen own the text and undo.
4. Build the GTK screen on GtkSourceView (GNOME's ready-made code editor), with VTE for the terminal, first covering only what the bar needs.

This is roughly 3–4 months of focused agent work with review. The biggest risk isn't GTK. It is that the Godot features have never been proven against a real Godot editor.

Nothing was changed while auditing. This is reading only. Nothing was run, apart from git and search commands.

---

## a. The editor surface today

**It is a stock QML `TextEdit`, with a lot of logic layered on top. It is not a widget of Forge's own.**
- The editor is `TextEdit { id: edit; objectName: "editor" … textFormat: TextEdit.PlainText }` at `apps/qml/Code.qml:2731-2873`, one per tab, inside a Repeater delegate `v` (Code.qml:1927-3112).
- Plain-text mode. Line numbers, the gutter, squiggles, guides, the extra cursors and so on are separate QML items drawn over it with `positionToRectangle` (Code.qml:2539-2730).

| Concern | Owner | Where |
|---|---|---|
| **Text buffer** | While a tab is open, the editor's own `QTextDocument`. Python follows it | `Doc.qdoc` "the editor's own document, once it has one: `text` follows it" (`apps/huginn_code.py:1103`). `_track` hooks `contentsChange` (:3044-3060). `_doc_changed` reads the changed span back with a `QTextCursor` (:3085-3118). `_took` updates `Doc.text`/version and starts lint, live marks and the unsaved-work stash (:3120-3150). Before an editor exists, `Doc.text` is the truth (:7915-7928) |
| **Undo/redo** | Qt's built-in `QTextDocument` undo stack. No custom stack | No QML code calls `undo()`/`redo()`, and Ctrl+Z is not handled by Forge. Python makes undoable edits through `QTextCursor.beginEditBlock`/`joinPreviousEditBlock` (`_doc_edit`, huginn_code.py:7891-7913). `inStep` stops reload from resetting the history (Code.qml:2045; huginn_code.py:3213) |
| **Multiple cursors** | QML JavaScript | `v.extra` and its functions: `addNext`, `selectEvery`, `addVertical`, `typeAll`, `moveAll`, `multiKey` (Code.qml:2271-2349). Box select at 2260-2270. Applied as one undo step through `Backend.multiEdit` (huginn_code.py:7930-7943) |
| **Selection** | `TextEdit`'s own (`selectionStart`/`End`, `persistentSelection`), plus `extra` for additional cursors. Smart select (`growSel`) asks the LSP's selectionRange | Code.qml:2206-2259, 2747 |
| **Syntax highlighting** | Python `CodeStyler(QSyntaxHighlighter)` (huginn_code.py:480-900), attached to the QML editor's `textDocument` that QML passes to `Backend.style` (Code.qml:2046 → huginn_code.py:3668-3709) | Tokens come from the toolkit-free TextMate engine `apps/huginn_textmate.py` (VS Code grammars), or from Forge's own rules. LSP semantic tokens lie over them (`decode_semantic`, :426). Large files are coloured lazily, a slice at a time (:3690-3708) |
| **In-file find/replace** | QML JavaScript `RegExp` on `edit.text` | `pattern`/`refind`/`step`/`replaceOne`/`replaceEvery` at Code.qml:582-630 (capped at 5000 matches). The bar is at 3113-3140 |
| **Project search/replace** | Python | `search_files` (huginn_code.py:1797), `replace_in_file` (:1884), `Code.search` (:4537), Replace All (:4610-4833) on a thread |
| Brackets, auto-close, indent | QML JavaScript | `findPair` at Code.qml:2355-2368. Auto-close and indent in `Keys.onPressed` (2788-2872). `indent` and `rewriteLines` at 2416-2425 |
| Offsets | UTF-16, the way Qt counts | `huginn_code_more.u16`/`from16` (`apps/huginn_code_more.py:386`, :552). `Doc.astral` (huginn_code.py:1104) |
| Minimap | Python `QQuickImageProvider` with `QPainter` | `MinimapProvider` (huginn_code.py:8639), registered at `apps/huginn_app.py:438` |

## b. What has no toolkit and can move to the core

"Pure" below means no PySide6 import at all (measured by grep). "Pure top, Qt class at the bottom" means the module's functions have no toolkit, but a module-level `from PySide6…` still runs whenever it is imported. That import has to move into the class's section (as `huginn_godot_link` and `huginn_shader_preview` already do with `try/except ImportError`) before the core can import these modules without Qt.

| Candidate | Module(s) | Qt imports and types | Verdict |
|---|---|---|---|
| LSP client | `LspClient` in `huginn_code.py:911-1090`; bridge `apps/huginn_lsp_tcp.py` (231 lines) | `QObject`, `Signal` (diagnostics, applyEdit, ready, failed, stopped), `QProcess`. The bridge has none | The bridge moves unchanged. The client is a port: about 180 lines; swap `QProcess` for `subprocess` + a loop fd watch, and the signals for core events |
| DAP client | `apps/huginn_debug.py` (1,271) | :27 `Property, QObject, QProcess, Signal, Slot`. Lines 1-383 (adapter choice: `adapter_for`, `godot_for`, `attach_for`, `csharp_for`, `unreal_for`, netcoredbg fetch, ptrace notes) are pure. `DapClient` :384 and `Debugger` :457 are Qt | Pure top moves unchanged. `DapClient` and `Debugger` are a port |
| Git | Parsers in `huginn_code.py:1265-1425` (`git`, `parse_status`, `parse_hunks`, `diff_rows`, `parse_blame`, `lane_graph`, `parse_log`, `show_rows`); `apps/huginn_vcs.py` (636, LFS/Perforce) | None. The operations (`refreshGit` :5013, `stage` :5295, `commit` :5328, `branches` :5742, `sync` :5824, `blame` :7225) are `Code` slots that use `threading.Thread` + `_back.emit` + `said` | Parsers and huginn_vcs move unchanged. The operations move with the event layer |
| File and project model | `Doc` (huginn_code.py:1092-1235), `list_files` :1702, `scope_globs`/`in_scope` :1730-1767, `search_text`/`search_files` :1768-1872, `replace_in_file` :1884, `make_new` :1568, `language_of` :329, workspaces (:3749-3893) | `Doc` is pure apart from the `qdoc` attribute and `astral`. The tree uses `QFileSystemWatcher` (:2027) and `QTimer` (`_soon`) | Mostly unchanged. `Doc` drops `qdoc` |
| Godot project model | `apps/huginn_godot_scene.py` (805), `huginn_godot_link.py` codec (:1-376), the Godot parts of `huginn_build` (`godot_command` :134, `godot_major` :116, tasks :261-280), `huginn_godot.py:1-434` (versions, downloads, `read_project`, `pick_for`) | godot_scene: none. godot_link: the Qt import is guarded (:377-379); `GameLink` uses `QTcpServer`. huginn_build: module import at :28. huginn_godot: module import at :34; `QNetworkInformation` in methods :468-476 | Moves once the module-level imports are guarded. `GameLink` (`QTcpServer`) and `GodotManager` are ports. All of these are ARCHITECT modules (AGENTS.md §4 "Forge and Games") |
| Extension registry | `apps/huginn_extensions.py` (453), `apps/huginn_vscode.py` (840) | None | Unchanged |
| Settings | `Code._load_state`/`setting`/`setSetting` (huginn_code.py:2061-2150), `STATE` json (:50), VS Code `settings.json` layering | Methods on the QObject. The data is plain dicts | Pull out into a small settings class. Easy |
| Command registry | **There is none in Python.** It is a 166-entry JS array in `Code.qml:222-396`, plus `paletteRows` (631-664) | — | New core code: commands as data (id, title, default key, when, handler) |
| Keybindings | `huginn_vscode.VSCODE_KEYMAP` (pure); custom keys in `Code` (:2396-2538, using `QKeySequence`/`QKeyCombination` to check them, :2414); dispatch in QML `win.edFree` (Code.qml:479) | `QKeySequence`, `QKeyCombination` | The keymap moves. Key parsing needs a toolkit-free check (or GTK's `Gtk.accelerator_parse` in the frontend) |
| Terminal backend | `apps/huginn_app_terminal.py` (551; ARCHITECT, shared with the Terminal app) | `QObject`, `QAbstractListModel` (`ShellRows` :19), `QTimer`, `QSocketNotifier` (:155), `QGuiApplication`. pyte + `pty.fork` (:139-141) | **Not moved.** GTK uses VTE instead. Forge's own part is only `Code._add_term`/`_drop_term` (huginn_code.py:5873-5935) |
| Emmet | `apps/huginn_emmet.py` (321) | None. Called from `Code.emmetAt` (:7070-7082) | Unchanged |
| Notebooks | `apps/huginn_notebook.py` (289): `parse`, `dump`, `new_cell`, `shown` are pure (1-178); `Kernel(QObject)` :179. `apps/huginn_nb_kernel.py` (158) runs in the kernel's own process | :21 `QObject, QProcess, QProcessEnvironment, Signal` | Pure top moves. `Kernel` is a small port. The cell logic in `Code` is at :3984-4180 |
| Build/tasks | `apps/huginn_build.py` (899): pure 1-585; `Lines(QAbstractListModel)` :586, `Builder(QObject)` :623 | :28 `QAbstractListModel, QByteArray, QModelIndex, QObject, QProcess, QProcessEnvironment, Qt, QTimer, Property, Signal, Slot` | Pure top moves. Builder is a port. ARCHITECT |
| Test discovery and parsing | `apps/huginn_code_tests.py` (419); parsers in huginn_code.py:1425-1560 | None | Unchanged |
| AI | `apps/huginn_code_ai.py` (762): pure 1-214, `ProjectAI(QObject)` :215; `apps/huginn_ai.py` pure until :902 | QtCore at code_ai:17. huginn_ai imports Qt inside its Qt section (:902-903) | Pure parts move. `ProjectAI` is a port. huginn_ai is shared (ARCHITECT) |
| Remote, container, features, ship, budgets, crash, Deck | `huginn_remote` (188), `huginn_container` (669), `huginn_features` (368), `huginn_ship` (660), `huginn_budgets` (605), `huginn_crash` (596), `huginn_remote_deck` (786), `huginn_bugcapture` (461), `huginn_protontest` (427) | None. bugcapture uses `gi.repository.Gio` in a function (:266) | Unchanged. All ARCHITECT except remote and budgets |
| Thin Qt wrappers | `huginn_shipping.py` (264, wraps huginn_ship), `huginn_code_deck.py` (221, wraps remote_deck), `huginn_code_studio.py` (pure 1-171; `StudioSetup` :172 uses `QProcess`), `huginn_code_game.py` (pure 1-86; `GameSide` :87, `BugReports` :362, `SceneSide` :576) | QtCore | Rewritten as plain core services. Small |
| `huginn_code_more.py` (845) | Snippet tables, UTF-16 helpers, … | None | Unchanged. The u16 helpers belong only to the Qt adapter |
| Shader preview | `apps/huginn_shader_preview.py` (724): Godot shader → GLSL translation is pure (1-553); Qt is guarded (:556-560); `ShaderPreview`, `QQuickImageProvider`, `QPainter` | Guarded | The translation moves. The preview is a GTK rewrite (GtkGLArea), outside the bar |

## c. Bound to QML: has to be written again in GTK

Everything in `apps/qml/Code.qml` (3,594 lines, 617 `Backend.` references, about 1,100–1,250 lines of JS logic), `NotebookView.qml` (138), `CodePlaces.qml` (61), `CodeFolderBtn.qml` (15), `ShipSheet.qml`, and the shared `AiPanel.qml`. By region:
- **Editor surface and everything drawn on it:** Code.qml:1927-3112. This covers the gutter, line numbers, folds, breakpoints, Git marks, squiggles, CodeLens, inlay hints, inline values, sticky scroll, minimap, ghost AI text, tweak pill, completion popup, signature help, quick-fix menu, peek, hover tip, Markdown and shader previews. It also includes the JS logic for multi-cursor, snippets, brackets, indent, line commands and in-file find (554-630).
- **File tree / explorer:** 1386-1416 (+ the context menu at 914-944).
- **Tabs and split view:** 773-790, 516-520, 3282.
- **Command palette:** 222-396 (commands), 631-678 (rows/choose), 891-913 (overlay).
- **Keyboard handling:** 461-486, 55 `Shortcut {}` items (714-772), and `Keys.onPressed` (2788-2872).
- **Dialogs ("sheets"):** `win.ask(kind)` → the card at 945-1370, with about 28 kinds: settings, keys, branches, rename, attach, remote, container, Deck, diff, history and others.
- **Side panels:** search plus hierarchy (1417-1481), source control (1482-1620), outline (1621-1637), problems (1638-1656), tests (1657-1709), game (1710-1801), bug reports (1802-1850, 809-890), AI (1851-1923).
- **Bottom panel:** build (3304-3359), debug: stack, breakpoints, variables, watch and console (3361-3476), terminal (3477-3514).
- **Status bar:** 3516-3594.
- **Start page and studio checklist:** 3141-3280.
- **File choosers:** CodePlaces.qml calls the shared `Picker` (QML context object, `apps/huginn_picker.py:124`, a QObject taking `QJSValue` callbacks).

## d. How tangled Qt is

Measured with grep. "Qt-name lines" counts lines that mention a Qt class name.

| File | Lines | PySide6 import lines | Qt-name lines | Notes |
|---|---|---|---|---|
| huginn_code.py | 8,678 | 7 (top :25-27; in functions :2038, 6066, 6071, 8583) | 420 | `Code(QObject)` :1934-8638: 206 `@Slot`, 68 Properties, 54 Signals, 24 `QTimer`, 12 `QProcess`, 84 `QVariant…` type strings, 17 `threading.Thread` + 18 `_back.emit` |
| huginn_debug.py | 1,271 | 1 | 61 | Qt from :384 on |
| huginn_build.py | 899 | 1 | 41 | Qt from :586 on |
| huginn_app_terminal.py | 551 | 5 | 49 | All Qt (ARCHITECT) |
| huginn_code_game.py | 733 | 4 | 45 | Qt from :87 on |
| huginn_ai.py | 1,324 | 2 | 41 | Qt from :902 on |
| huginn_godot.py | 874 | 3 | 34 | Qt from :435 on |
| huginn_code_studio.py | 496 | 2 | 29 | Qt from :172 on |
| huginn_shader_preview.py | 724 | 3 (guarded) | 29 | |
| huginn_shipping.py | 264 | 1 | 29 | Whole file is a wrapper |
| huginn_code_ai.py | 762 | 1 | 21 | Qt from :215 on |
| huginn_code_deck.py | 221 | 1 | 17 | Wrapper |
| huginn_godot_link.py | 568 | 2 (guarded) | 14 | |
| huginn_notebook.py | 289 | 1 | 9 | |
| huginn_deck.py | 446 | 1 (in a function) | 3 | `QImage` in one function, :117-121 |
| emmet, extensions, vscode, textmate, vcs, container, features, remote, ship, budgets, crash, bugcapture, protontest, remote_deck, store, code_tests, code_more, lsp_tcp, nb_kernel, godot_scene | — | 0 | 0 (code_more: 2, both inside strings; store: 1, in a comment) | Pure |

**Qt is not only at the edges.** Its types run through Forge's logic in six places. These are the worst knots:
1. **The god object.** `Code(QObject)`, huginn_code.py:1934-8638 (~6,700 lines, 47 sections from "remembering" to "one Code at a time"). The domain logic lives in QObject methods that read and write QML-shaped state (`QVariantMap`/`QVariantList`), and talk back through `changed`, `said` and other Signals. Background work hops back to the main thread through `_back = Signal(object)` connected to `lambda fn: fn()` (:1949, 1960).
2. **The text belongs to Qt.** `Doc.qdoc` is the source of truth while a tab is open, through these pieces:
   - `QTextCursor` reads and writes (:3099-3101, 7899-7911).
   - `findBlock` for line/column (`lineColOf`, :3177-3183).
   - `QSyntaxHighlighter` attached to a document QML hands over (:3668-3709).
   - `contentsChange` tracking (:533-536, 3044-3060).
   - UTF-16 offsets (huginn_code_more.py:386, 552).
3. **Protocol clients are QObjects on `QProcess`:** `LspClient` (:911), `DapClient` (huginn_debug.py:384), `Builder` (huginn_build.py:623), `Kernel` (huginn_notebook.py:179), `StudioSetup`, `GodotManager`.
4. **Timers as program logic:** 24 `QTimer`s in `Code` (lint 500 ms, live marks 600 ms, stash 2 s, auto-save, notebook flush, remote and container polls, file-watch debounce, :1980-2036), and 12 `QTimer.singleShot`.
5. **Logic in QML JS:** find, brackets, indent, multi-cursor, snippets, completion filtering and scoring, command palette, key dispatch. That part has to be written again, not ported.
6. **Platform services in Qt:**
   - Single instance through `QLocalServer`/`QLocalSocket` (:8580-8617).
   - `QFileSystemWatcher` (:2027).
   - `QStandardPaths` (:2489).
   - `QGuiApplication` clipboard (:6066-6071).
   - Minimap and shader thumbnails through `QQuickImageProvider`.
   - `GameLink` on `QTcpServer`.

**The good news.** Ten of the modules Forge leans on have no Qt at all, and seven more already put their logic in plain functions above a Qt class at the bottom. That pattern (functions at the top, a Qt class at the end) is consistent and makes extraction mechanical.

## e. Features the GTK port must keep: inside the editor widget versus around it

| Feature | Logic (core) | Inside the editor widget | Around it |
|---|---|---|---|
| Emmet | `huginn_emmet` (all) | Tab trigger (Code.qml:2835) and insertion | — |
| Notebooks | `huginn_notebook` parse/dump, `nb_kernel`, `Code` :3984-4180 | Each cell is its own small editor with highlighting (`styleCell`, huginn_code.py:3711-3727) | NotebookView.qml (cells, outputs, run controls) |
| AI | `huginn_ai`, `huginn_code_ai` (secret check, apply) | Ghost suggestions (Code.qml:1946-1985, 2751-2755) | AI panel (1851-1923, AiPanel.qml), review overlay (402-458) |
| Debugging | `huginn_debug` (adapters, DAP, breakpoints) | Breakpoint gutter and editor (2662-2703), stopped line, inline values, hover evaluation | Debug panel (3361-3476), floating bar (3283-3295), attach and launch sheets |
| Extensions | `huginn_extensions`, `huginn_vscode` (grammars, themes, snippets, keymaps) | Grammars and themes feed highlighting | Extensions sheet, palette entries |
| Godot run/attach | `huginn_build` tasks, `huginn_debug.godot_for`, `huginn_code_game` (live link) | Live tweak pill (2764-2783) | Build panel, game panel (1710-1801), palette |
| Git | Parsers, `huginn_vcs`, `Code` Git methods | Change marks, blame column, conflict blocks, "put back" | Source control panel (1482-1620), branch and diff sheets, status bar |
| Terminal | — (VTE) | — | Bottom panel |
| Godot versions | `huginn_godot` (versions, downloads), `huginn_code_studio` | — | Godot Manager app, studio checklist (3163-3280) |
| Shipping | `huginn_ship` | — | ShipSheet.qml |
| Tests | `huginn_code_tests`, parsers | CodeLens run/debug links | Tests panel (1657-1709) |
| LSP extras (rename, references, hierarchy, inlay hints, semantic colours, folding, sticky scroll, quick fixes, signature help) | `Code` :6085-8193 | Most of it | Hierarchy in the search panel |

For the bar, the editor-widget work is: completion, diagnostics, hover, definition, breakpoint gutter, stopped-line marker and highlighting. The rest of the bar sits around the editor.

## f. Recommended split

**Layout.**
- AGENTS.md §5.5: `scripts/build.sh:519-521` installs only `apps/*.py` and `apps/qml/*.qml`, flat. `apps/huginn_osupdate.py:435-437` ships the same globs (and refuses updates that don't compile, :272). So real packages `forge_core/` and `forge_gtk/` need both of those changed first. That is ARCHITECT work.
- Recommendation: create the packages only after that change lands. Until then, use flat prefixed files (`apps/forge_core_lsp.py`, `forge_core_dap.py`, `forge_core_project.py`, `forge_gtk_window.py`, …). They ship today unchanged and can be moved into packages later with a mechanical rename.
- A rule enforced by test: no `forge_core_*` file may import PySide6, gi or huginn_app. The model is `scripts/tests/app_split_test.py`.

**`forge_core` contents.**
- Everything in §b marked "unchanged" or "pure top", plus new pieces:
  - An event and loop interface.
  - A `Document` without `qdoc`.
  - A `Workspace` service: what `Code` does now, as plain Python with events.
  - A command registry as data.
  - Settings.
  - The LSP, DAP, Builder and Kernel clients on `subprocess`.
- `huginn_code.Code` becomes a thin QObject façade over `Workspace`, so the frozen QML keeps working during the move.

**Events in place of Qt signals.** A small core module (~150 lines) provides:
- `Event`: a list of callbacks, `connect`/`emit`.
- A `Loop` protocol: `post(fn)` (from any thread → the UI thread), `later(ms, fn) -> handle`, `watch_fd(fd, fn)`, `watch_path(path, fn)`.

It has three implementations:
- GLib: `GLib.idle_add`, `GLib.timeout_add`, `GLib.unix_fd_add_full`, `Gio.FileMonitor`.
- Qt: what exists today. `QTimer`, `QSocketNotifier`, the `_back` pattern.
- Headless, for tests: a `selectors` loop plus a queue, with polling for paths.

What this replaces:
- The 18 `_back.emit` sites become `loop.post`.
- The `QTimer`s become `loop.later`.
- `QProcess` becomes `subprocess.Popen(stdin=PIPE, stdout=PIPE)` with non-blocking reads through `watch_fd`.

Core objects shouldn't be GObjects. The GTK frontend subscribes to core events and updates widgets, and it already runs on the main loop through `post`.

**Text buffer and undo.** The frontend's buffer owns the text and the undo stack while a tab is open. GTK 4's `GtkTextBuffer` has undo built in. The core keeps the copy it already keeps today (`Doc.text`, version), through a small adapter interface:
- `on_change(at, removed, inserted)` from the frontend.
- `apply_edits(edits, one_step: bool)` from the core.

Core offsets are Python `str` indices (code points). LSP's UTF-16 conversion stays in the core. GTK's `GtkTextIter` offsets also count characters, so the Qt-only `u16` handling moves into the Qt adapter. That is a simplification.

**GtkSourceView 5 versus an editor of our own: recommend GtkSourceView 5.** It covers most of what the bar needs:
- Buffer, undo and redo.
- Search (`GtkSourceSearchContext`, regex).
- Bracket matching, auto-indent and smart backspace.
- Snippets.
- Completion (`GtkSourceCompletionProvider`) and hover (`GtkSourceHoverProvider`).
- Gutter marks (`GtkSourceMark`/`MarkAttributes`) for breakpoints, the stopped line and diagnostics.
- Line numbers and current-line highlight.
- A built-in minimap (`GtkSourceMap`).
- Vim mode.

Known gaps:
- **No multiple cursors.** GtkSourceView has none as far as I know; not checked against the 5.x API docs.
- **No code folding.**
- Inlay hints, CodeLens, sticky scroll and inline values need custom overlays or child anchors.
- **Highlighting.** GtkSourceView uses its own `.lang` files. Whether a GDScript `.lang` ships with Ubuntu 26.04's GtkSourceView is unchecked. There are two options:
  - (1) Keep `huginn_textmate` (VS Code grammars, already tested) and apply its tokens as `GtkTextTag`s, a slice at a time, on idle. That is the same lazy scheme as `CodeStyler` (huginn_code.py:3690-3708), and keeps extensions' grammars and themes working.
  - (2) Write a `gdscript.lang`.

  Recommend (1), with a timing check on a large file before committing to it.

None of the gaps is on the bar. An editor of our own (a custom `GtkWidget` with its own snapshot drawing) would mean rewriting layout, input methods and accessibility. That is months of work, for features the bar doesn't need.

**Terminal: VTE.** Use `Vte.Terminal` for GTK 4 (namespace Vte 3.91; package name to confirm, unchecked) with `spawn_async` in the project folder. This replaces the pyte `Shell` for Forge. Unchecked: how remote/SSH and container terminals pick their command today (`self._shell_class(self._settings, self._root)`, huginn_code.py:5877). That needs reading before porting.

**File choosers (AGENTS.md §6, "Picker").**
- The shared `Picker` (`apps/huginn_picker.py:124`) is a QObject with `QJSValue` callbacks, so GTK can't call it.
- Its rules are toolkit-free in shape: the portal call, the `BadPlace` checks, and "save writes nothing" (huginn_picker.py:30-123).
- Recommended: the ARCHITECT splits those into a toolkit-free module (Gio D-Bus to `org.freedesktop.portal.FileChooser`, with `huginn_portal_name.said_who`), and a small GTK wrapper uses it. Forge-GTK doesn't build a chooser of its own.
- Whether `Gtk.FileDialog` goes through the portal by default outside a sandbox is unchecked. Using it directly would bypass Picker's checks anyway.

**Single instance.** `Gtk.Application` with an application id and `HANDLES_OPEN` replaces the `QLocalServer` door (huginn_code.py:8580).

**How the tests move** (42 `scripts/tests/code_*` files, 12,322 lines):
- 3 are pure: `keymap_label`, `perforce_stream`, `perforce_text`.
- 5 import Qt only through `huginn_code`/`huginn_debug`: `fallback_save`, `helper_download`, `language_install`, `npm_lock`, `perforce_actions`. They become core tests once the imports are clean.
- 14 use QtCore or a `QGuiApplication` with no window: `ai_review`, `round10`, `safe_apply`, `container_real_check`, `extension_recovery`, `extensions_real_check`, `fuzz`, `lsp_safety`, `lsp_trust`, `round5`-`round9`. These test the backend and become core tests on the headless loop. `lsp_trust` also runs pieces of the QML text and keeps that part for QML.
- 20 drive the real QML window: `big_check`, `debug`, `glass_ui`, `grammars`, `intellisense`, `picker`, `reading`, `replace`, `round11`-`round20`, `search`, `speed`. Most have a part with no window plus a `--window`/`ui` part. The no-window parts move to the core. The window parts stay as tests of the frozen QML frontend, or are rewritten for GTK.
- All three CI suites (`code_intellisense_test`, `code_speed_test`, `code_grammars_test`; `.github/workflows/huginn-os.yml:163`) are window tests. Each needs a core counterpart before the QML frontend stops being the one CI checks.
- `scripts/ci-smoke.py` draws QML only. A GTK frontend needs its own headless smoke check. That is ARCHITECT work. Options are GTK's Broadway backend or a headless Wayland compositor; neither is checked in CI.
- Non-code tests that import Forge's ARCHITECT modules also need to keep passing: `included_test`, `leftovers_round2_test` and `ship_test` (in CI), and `godot_manager_test`, `game_testing_test`, `signin_test`, `tools_directory_update_test`, `fuzz_round3_test`.

## g. Rough effort and risks

These are rough estimates in focused agent-weeks including review, not calendar time. They assume one agent at a time on the core, because it is one knot.

| Phase | Work | Rough size |
|---|---|---|
| 0 | Decisions (see Open questions). Bar checks on a real Godot 4 editor: LSP on 6005, DAP on 6006, run scene/project. Fix whatever fails. Add plain "run this scene" and Godot attach (if Godot's DAP allows it) | 1–2 weeks. **Do this first:** it is the bar, and toolkit-independent |
| 1 | Split `huginn_code.py` into modules, no behaviour change (product_plan.md:74 already asks for this). Keep `huginn_code.X` names working for the 42 tests | 1–2 weeks |
| 2 | Core loop/event module (three backends). Port `LspClient`, `DapClient`, `Builder`, `Kernel`, `StudioSetup` off `QProcess`/`QTimer`. Guard module-level PySide6 imports in debug, build, godot, notebook, code_ai, code_game, studio (ARCHITECT for build, godot, code_game). Qt adapter keeps QML working | 1.5–2 weeks |
| 3 | `Document` without `qdoc`. Editor adapter interface. `CodeStyler` behind the Qt adapter. Offsets in code points | 1–2 weeks. Highest regression risk in the core |
| 4 | `Workspace` service out of `Code` (206 slots, 68 properties, 54 signals). `huginn_code.Code` becomes a façade. Command registry and settings as data. Move about 22 tests to the core | 2–3 weeks |
| 5 | GTK MVP for the bar:<br>• Adw window, Adw.TabView tabs, file tree<br>• GtkSourceView editor with highlighting, completion, hover, diagnostics, definition<br>• Breakpoint gutter, debug panel<br>• Build panel with Godot run project/scene<br>• Git panel, VTE terminal<br>• Godot versions (launch Godot Manager first)<br>• Command palette, minimal settings, portal file choosers, single instance, GTK smoke test | 4–6 weeks |
| 6 | Beyond the bar: AI panel and ghost text, notebooks, Emmet, extensions UI, shader preview, game panel, Deck, shipping, tests panel, remote/container, Perforce/LFS UI, multi-cursor (custom), folding, inlay hints, CodeLens, sticky scroll | 4–8+ weeks |

**Total to a GTK Forge meeting the bar:** roughly 10–17 agent-weeks (phases 0–5). Full parity adds 4–8+ more.

**Biggest risks**
1. **Godot integration is unproven against a real Godot editor.** LSP and DAP were tested with stand-ins or headless Godot (notes.md:1185, 1313-1317), and Godot attach doesn't exist. If these fail, no frontend fixes them. Do phase 0 first.
2. **The text ownership change (phase 3).** Today's correctness depends on Qt's document: undo blocks, UTF-16 offsets, lazy colouring. Moving it can bring back lost-edit or desync bugs. Backlog 108 and 112 (save races, silent failed saves) are already open in this area.
3. **GtkSourceView's gaps.** No multi-cursor and no folding. TextMate tokens applied as `GtkTextTag`s may be slow on big files (unmeasured).
4. **Ownership.** `huginn_build`, `huginn_code_game`, `huginn_godot*`, `huginn_vcs`, `huginn_ai`, `huginn_app_terminal`, `huginn_picker` and `huginn_app.py` are ARCHITECT, and Games imports `huginn_code_game`. Much of the core extraction is ARCHITECT work, not worker work.
5. **New dependencies.** The package lists have `python3-gi` (`config/package-lists/45-huginn-more-apps.list:14`) and `python3-pyte`, but no GTK 4, libadwaita, GtkSourceView 5 or VTE typelibs (grep found none). Adding them needs ARCHITECT approval (AGENTS.md §6) and a package check against 26.04.
6. **Two frontends at once.** The QML frontend is frozen but still the one CI and every window test exercises. Until phase 5 has its own tests, a core change can only be checked through QML.
7. **Main-thread blocking.** There are 32 `subprocess.` calls in huginn_code.py (e.g. `git(…, timeout=20)` at :1265). Which of them run on the UI thread is unchecked. GTK will freeze in the same places Qt does.

## Open questions

1. **Packaging:** should Forge stay installed into `/usr/share/huginn-apps` (flat, so prefixed files) or get real packages (`build.sh` and `huginn_osupdate.py` changed first, by the ARCHITECT)? With Sunna OS paused, is Forge still shipped only through the Sunna image and Software Update, or also on its own (e.g. Flatpak or pip) on a stock distribution? That changes where GTK, libadwaita, GtkSourceView and VTE come from.
2. **Does the frozen QML frontend keep shipping and stay tested** while GTK is built, and when may it be removed? This decides whether the Qt adapter in phases 2–4 is worth keeping long-term.
3. **Godot versions in GTK:** keep launching the QML Godot Manager app, or add a GTK version page inside Forge? The first keeps the Qt stack as a dependency.
4. **Godot attach:** does the bar's "attach the debugger" mean attaching to a game already running from Godot's editor? (Godot's DAP "attach" support wasn't checked.) Or attaching to a game Forge started (`--remote-debug`, today only a profiler link)?
5. **Highlighting:** keep VS Code TextMate grammars (`huginn_textmate`, consistent with extensions and themes) on top of GtkSourceView, or switch to GtkSourceView `.lang` files?
6. **Multi-cursor and folding:** these work today in QML, and GtkSourceView lacks both. Are they required for the GTK frontend, and when?
7. **Picker for GTK:** will the ARCHITECT split `huginn_picker`'s portal call and checks into a toolkit-free module? Or may Forge-GTK use `Gtk.FileDialog` (if confirmed to use the portal)?
8. **Who owns the core:** most of what moves is ARCHITECT code (huginn_build, huginn_code_game, huginn_godot*). Should Forge's core take ownership of these, given Games, Godot Manager and the shell's game tester also import them?
9. **GTK test environment:** which headless GTK backend will CI use? Neither Broadway nor a headless Wayland compositor is set up today.

## Files opened

Read directly (whole file or the ranges named):
- `AGENTS.md` (the whole file, given as context).
- `apps/huginn_code.py`:
  - :1-24, 480-500, 911-1000, 1092-1130, 1934-2040, 2485-2540, 3085-3185, 3665-3730, 5840-5935, 7888-7945, 8420-8440, 8499-8560, 8578-8600, 8639-8650.
  - Plus grep outlines: classes, functions, section markers, Qt names, threads.
- `apps/huginn_debug.py`: :1-30, 252-268, 347-383, 384-480.
- `apps/huginn_lsp_tcp.py`: :1-30.
- `apps/huginn_app.py`: :300-330, 430-480, plus the imports.
- `apps/huginn_app_terminal.py`: grep outline.
- `apps/huginn_godot_link.py`: :370-400.
- `apps/huginn_shader_preview.py`: :548-575.
- `apps/huginn_build.py`: :623-640, plus a grep for Godot tasks.
- `apps/huginn_notebook.py`: :179-200.
- `apps/huginn_picker.py`: :14-43, 124-140.
- `apps/qml/CodePlaces.qml`: the whole file.
- `apps/qml/Code.qml`: :2725-2830, plus greps.
- `docs/forge_bar.md`: the whole file.
- `docs/backlog.md`: grep for items 91, 108, 112, 120, 125, 134, 155, 158.

Read by helper agents (read-only) that reported back with line references:
- `apps/qml/Code.qml` (the whole file, region inventory), `apps/qml/NotebookView.qml`, `apps/qml/CodeFolderBtn.qml`.
- All 42 `scripts/tests/code_*.py` files, and `scripts/tests/picker_window.py`.
- `docs/product_plan.md` (the whole file).
- The Forge sections of `docs/notes.md`.
- `git show 0172fab`.
- `git grep -il "gtk\|Adw\|gi.repository"`. There is no GTK code for Forge anywhere. The only Forge-file hit is a false match on "Adw" inside "BlueprintReadWrite" in `apps/huginn_code_more.py:60`. GTK in the repo is the shell's GTK 3 menu module (`gtk/`), the compositor's gtk-shell protocol, the GTK theme, and `gi.repository.Gio` use in apps.
- No file or folder is named `forge_core*` or `forge_gtk*`. The only `forge*` files are `apps/data/forge-npm-lock.json` and `docs/forge_bar.md`.

Measured by grep only (imports, class lists, Qt-name counts), not read through:
- `huginn_code_ai`, `huginn_code_deck`, `huginn_code_game`, `huginn_code_more`, `huginn_code_studio`, `huginn_code_tests`.
- `huginn_extensions`, `huginn_emmet`, `huginn_nb_kernel`, `huginn_remote`, `huginn_shipping`, `huginn_textmate`, `huginn_budgets`, `huginn_vcs`.
- `huginn_container`, `huginn_vscode`, `huginn_remote_deck`, `huginn_deck`, `huginn_features`, `huginn_ship`, `huginn_godot`, `huginn_godot_scene`.
- `huginn_store`, `huginn_ai`, `huginn_crash`, `huginn_bugcapture`, `huginn_protontest`.
- `config/package-lists/*`, `scripts/build.sh` (:515-528), `apps/huginn_osupdate.py` (:272, 435-437).

The names in the task brief all matched real files; nothing was somewhere else or named differently. The only files Forge uses that the brief didn't name are `ShipSheet.qml`, the shared `AiPanel.qml`, and the terminal backend `huginn_app_terminal.py`.

**Unchecked** (stated where it matters above):
- Godot DAP attach support.
- Whether a GDScript `.lang` ships with GtkSourceView on 26.04.
- GtkSourceView 5 multi-cursor and inlay support.
- `Gtk.FileDialog`'s use of the portal.
- The VTE package name.
- How remote and container terminals start.
- Which `subprocess` calls block the UI thread.
- The internals of the grep-only modules beyond their imports.
