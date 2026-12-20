# AGENTS.md — rules for AI coding agents working on Sunna OS (formerly Huginn OS)

> DRAFT. Open questions are collected in §10.

## 0. Roles

- **ARCHITECT** = the primary Claude Code session plus the human. Owns every path marked ARCHITECT.
- **WORKER** = Codex, Antigravity (Gemini, via Kepler; used for big read-heavy or multi-file sweeps), or a delegated Claude
  session. Works on one app, inside the paths its task assigns.
- **Agents push their own finished work to `dev`** once it passes the completion gate in §8. No agent merges
  another agent's branch. Anything beyond that, such as merging other branches, closing PRs or promoting `dev` to
  `stable`, is the human's.

## 1. Project overview

Sunna OS (called Huginn OS until December 2026) is an Ubuntu 26.04-based Linux distribution with its own desktop: a Wayland compositor written in Rust on
Smithay (`compositor/`), a Python + QML shell (`shell/`), and 50+ apps that run from one Python program plus one QML
page each (`apps/`). `scripts/build.sh` builds a bootable ISO. **The name people see is Sunna OS; the code's own names stay
`huginn`** (`huginn_*` files, `org.huginn.*` D-Bus names, `/usr/share/huginn-*`, the old `huginn-os` branch), and the browser is still
called Huginn. Write "Sunna" in anything shown to people, and keep the internal names as they are. Installed systems **update themselves from this
repository's `stable` branch**, which only the human moves, by promoting a checked commit from `dev` (§7). Whatever lands on `stable` ships
to every installed machine. (Machines that haven't moved yet still follow `huginn-os`, which is kept as an exact copy of `stable`.)

## 2. Repository map

The working branch is **`dev`** (to be the GitHub default). `stable` is what installed machines run, and `huginn-os` is a copy of it (§7).
`main` contains only a README.

| Path | Contents | Owner |
|---|---|---|
| `compositor/` | Rust Wayland compositor (`src/*.rs`, `src/shell/`), `Cargo.toml`, `Cargo.lock`, protocol XML in `resources/` | ARCHITECT |
| `third_party/smithay/` | Vendored Smithay (pinned commit, patched for tearing page flips) | ARCHITECT |
| `third_party/{lhdc,libiamf,xdg-desktop-portal-wlr}/` | Outside code built into the image | ARCHITECT |
| `shell/` | Shell: `huginn_shell.py`, `huginn_system.py`, `huginn_compositor.py`, greeter, locker, `qml/` (TopBar, Dock, Launcher, ControlCentre, Shell.qml…) | ARCHITECT |
| `apps/huginn_app.py` | The one program that launches every app (`APPS` registry, `main()`: backend dispatch and QML context). The backends it starts are in `huginn_app_*.py` | ARCHITECT |
| `apps/huginn_app_core.py` | The file and Trash helpers those backends share; standard library only, no Qt (also imported by `huginn_more`) | ARCHITECT |
| `apps/forge_core/`, `apps/forge_qml/`, `apps/forge_gtk/` | Forge's packages (`docs/forge_core_plan.md`): the core with no toolkit, the frozen Qt/QML adapters, and the future GTK frontend. The core imports neither frontend nor any toolkit, and the frontends never import each other (`scripts/tests/forge_core_imports_test.py`). `apps/huginn_code.py` is only a forwarder to them until QML Forge retires. Forge's Qt backend is `forge_qml/code.py` plus its `code_*.py` section modules. Child processes run through `forge_core/process.py` (Linux pipes, exit seen through a pidfd) and the language-server protocol is `forge_core/lsp.py`; `forge_qml/qt_loop.py` and `forge_qml/code_client.py` adapt them to Qt; `huginn_lsp_tcp` stays the local Godot bridge. The debugger connection and model are `forge_core/dap.py` (Qt side `forge_qml/dap_qt.py`; `huginn_debug.py` picks adapters and keeps the old public names); builds, notebook kernels and cloning run on the same process runner (`forge_core/build_process.py`, `kernel.py`, `clone.py`). `forge_core/workspace.py` is the editor session with no window (settings, Git, project and search, build and run, language servers, the debugger); the Qt `Code` owns one `Workspace` and forwards to it. Calls that block the window's thread today, and must not in GTK, are listed in `docs/forge_gtk_blocking_calls.md`. `apps/forge_gtk/trial/` is the stand-alone G0 trial kit (`docs/forge_gtk_plan.md` §4): copy the whole folder, `dist/` included, and run `python3 forge_trial.py --all` in a terminal. Node and Qt are only for rebuilding its bundle and its colour reference. It is removed or folded into G1 after the trial. The text itself: the editor on screen owns it and Undo, and the core keeps a numbered copy (`forge_core/{document,text_units,editor_api}.py`; the Qt editor is `forge_qml/qt_editor.py`). Offsets between them are UTF-16, edits from the core quote the copy's version and are refused if it is stale, and Save waits for the editor's pending changes (`docs/forge_text_surface.md`) | ARCHITECT (`forge_core`, which takes the Godot modules Games uses); `forge_qml` and `forge_gtk` are Forge's (§4) |
| `apps/huginn_app_*.py` | Backends split out of `huginn_app.py`, one file per app (Music and Media Player share `huginn_app_media`), loaded when its app starts and still reachable as `huginn_app.X` (`_MOVED`). They must never import `huginn_app` (`scripts/tests/app_split_test.py`). `huginn_app_calendar` (QtCore only) is also imported by `huginn_accounts`, `huginn_sessiond`, `huginn_signin_widgets` and the shell, and `huginn_app_screenshot` by `huginn_auth`; `huginn_app_thumbs` is the small pictures of Files and Photos | ARCHITECT |
| `apps/qml/` (shared components) | Every QML file in `apps/qml/` that is **not** an app page named in `APPS`: Btn, Card, ColourPanel, Field, Glyph, GlassWindow, Island*, Label, Pressable, PressRow (a Pressable in a list: arrows, Home, End, Return, the Menu key), PressList (a long list with one Tab stop), Rail, Ring, Seg, Toggle, ToolBtn, TextBox, Toast, FileChooser, Portal*, Session*, Set* (Settings pages), … | ARCHITECT |
| `apps/` (shared modules) | Modules imported from more than one app or from shell/system, e.g. `huginn_more`, `huginn_extra`, `huginn_vault`, `huginn_live`, `huginn_menu`, `huginn_look`, `huginn_store`, `huginn_recent`, `huginn_ai`, `huginn_capture`, `huginn_clipboard`, `huginn_colour`, `huginn_iamf`, `huginn_lazy`, `huginn_picker`, `huginn_helpers`, `huginn_packages`, `huginn_games`, and for dragging between apps `huginn_dragout` and `huginn_dropin`, `huginn_projects` (the Pro apps' projects, for Search everything), `huginn_portal_name` (tells the desktop portal which app asks; every question sent through GLib goes through its `said_who`), `huginn_handoff` (opens a working copy in another app and brings each saved version back; used by Clips), `huginn_unpack` (reads zips and PNGs from strangers, with a limit on what really comes out; standard library only; used by Easel, `huginn_ooxml` and the thumbnails), `huginn_thumb_files` (opens any file safely for a small picture; used by `huginn_app_thumbs`), and `huginn_colour_panel` (colours used lately, a typed colour read, one taken from the screen) | ARCHITECT |
| `apps/` (system / security) | `huginn_sessiond`, `huginn_osupdate`, `huginn_release`, `huginn_snapshots`, `huginn_install_engine`, `huginn_installer`, `huginn_first_start`, `huginn_signind`, `huginn_signin_widgets`, `huginn_pam`, `huginn_polkit`, `huginn_pk`, `huginn_auth`, `huginn_accounts`, `huginn_portal*`, `huginn_sync`, `huginn_settings`, `huginn_phoned`, `huginn_sharing`, `huginn_devices`, `huginn_razer`, `huginn_corsair` | ARCHITECT |
| `apps/` (more shared modules, checked with grep 2026-12-11; importers in brackets) | `huginn_office` (Notes, Photos and Documents in `huginn_app`, plus Writer, Sheets, Slides; see the Office contract in §4), `huginn_alarms` (Clock in `huginn_app`, `shell/huginn_island`), `huginn_chars` (`huginn_app`, shell), `huginn_iconwrap` (`huginn_looks`, shell, `scripts/make-icons.py`), `huginn_mail` (`huginn_app`, `huginn_accounts`, `huginn_vault`), `huginn_reminders` (`huginn_app`, `huginn_mail`, `shell/huginn_shell`, `shell/huginn_today`), `huginn_privacy` / `huginn_shortcuts` / `huginn_updates` (`huginn_app`, `huginn_helpers`; privacy also shell), `huginn_screencast` (`huginn_app`, `shell/huginn_gametest`), `huginn_shader_preview` / `huginn_vcs` (`huginn_app`, `huginn_code`), `huginn_dictate` (`huginn_app`, `huginn_captions`, `libexec/huginn-dictate`), `huginn_storage` (`huginn_monitor`, `huginn_settings`) | ARCHITECT |
| `apps/` (game build, test and crash chain, shared by Forge, Games and the shell's game tester) Forge's Godot modules now live in `apps/forge_core/` (`godot`, `build`, `game`, `godot_link`, `godot_scene`; see the Forge packages row), `huginn_bugcapture`, `huginn_crash`, `huginn_frametimes`, `huginn_report` (each used by several of Forge's files, `huginn_games`, `huginn_gametesting`, `huginn_settings`, `shell/huginn_gametest`), `huginn_gametesting` (`huginn_games`), `huginn_container`, `huginn_features`, `huginn_vscode`, `huginn_remote_deck`, `huginn_deck`, `huginn_protontest`, `huginn_ship` (each used through `forge_core.build`, `huginn_games` or several Forge files) | ARCHITECT |
| `apps/` (more of the backends in `huginn_app_*.py`) | `huginn_photoedit` (Photos), `huginn_storefront`, `huginn_debapps` (App Store), `huginn_deskprefs` (`huginn_app` itself), `huginn_drives` (Files, and `huginn_sessiond`) | ARCHITECT |
| `apps/` (more system / security, used by Settings, sessiond, the shell or `config/overlay`) | `huginn_3d`, `huginn_autostart`, `huginn_caller`, `huginn_captions`, `huginn_included`, `huginn_lhdc`, `huginn_lighting`, `huginn_looks`, `huginn_pads`, `huginn_pick_screen`, `huginn_pinentry`, `huginn_sounds`, `huginn_sun` (`huginn_portal_ask`, `huginn_portal_more`, `huginn_portal_settings` are under `huginn_portal*` above) | ARCHITECT |
| `apps/` (per-app) | App-only modules + the app's QML page (see §4) | WORKER (one app per task) |
| `apps/data/` | Bundled data: emoji list (Characters), wipe patterns in `lumas/` (Clips), store kits/picks (App Store), VS Code's TextMate grammars in `grammars/` (Code, with their own licence files). Installed by `scripts/build.sh:525` and shipped by Software Update (`apps/huginn_osupdate.py:395-398`) | ARCHITECT |
| `apps/shots/` | 26 old app screenshots (PNG). No code reads them; not installed by build.sh or Software Update | ARCHITECT (PROPOSED — confirm; §10) |
| `apps/help/` | Help pages (`<topic>.md`), shipped by build.sh and Software Update | Help worker (§10) |
| `tokens/` | `tokens.json` (single source of colours/shapes), `gen_theme.py` | ARCHITECT |
| `qt/`, `gtk/` | Huginn's Qt platform theme/style/layer-shell (C++, CMake), GTK menu module (C) | ARCHITECT |
| `shaders/` | Live wallpaper sources (`live/*.frag`, `common.glsl`), compiled by `scripts/make-live-wallpapers.py` | ARCHITECT |
| `pointers/` | `make_pointers.py`, run by `scripts/build.sh:499-510` and by Software Update (`apps/huginn_osupdate.py:581-587`); tested by `scripts/tests/pointers_test.py` | ARCHITECT |
| `branding/` | Sunna OS's logo (the sun) and the browser's (the raven), SVG, used by `scripts/make-icons.py` | ARCHITECT |
| `prebuilt/` | Ready-built compositor / Qt / GTK parts + `.for` source-hash notes, handed out by Software Update | ARCHITECT |
| `config/` | `build.conf`, `update.conf`, `package-lists/`, `hooks/`, `overlay/` (files copied into the image, incl. `.desktop` files, systemd units, polkit, PAM) | ARCHITECT |
| `scripts/*.sh`, `scripts/*.py` | Host setup, build, QEMU, lint, CI smoke, icon/wallpaper generators | ARCHITECT |
| `scripts/tests/` | Deeper test suites (`<area>_*_test.py`, `*_ui.py`, `*_fuzz.py`, `*_real_check.py`) | Workers may **add** tests for their app; editing others' tests is ARCHITECT. `picker_window.py` isn't a test: tests of apps that use Picker share it (the app's real window, the real Picker, a stand-in portal) |
| `.github/workflows/huginn-os.yml` | CI | ARCHITECT |
| `ruff.toml` | Python lint rules | ARCHITECT |
| `native/`, `patches/` | `huginn-grab.c`; xwayland-satellite patch | ARCHITECT |
| `docs/notes.md`, `README.md` | Project's detailed log / overview | ARCHITECT (workers propose text in their final message) |
| `docs/product_plan.md` | Where the Pro apps are going, in what order, and what moves to Rust | ARCHITECT |

## 3. Build, test and lint commands

All commands are copied exactly from the repo. Run from the repository root on Linux.

### Full image build (Ubuntu 24.04/26.04 host, root, ~25 GB) — source: README.md "Build it"
```sh
sudo scripts/00-host-setup.sh        # once
sudo scripts/build.sh --check        # bootstrap, and check every package name resolves
sudo scripts/build.sh                # full build -> out/huginn-os-0.1-<date>-amd64.iso
scripts/test-qemu.sh                 # boot it (UEFI); add --bios for legacy boot
```
Faster rebuilds (scripts/build.sh header): `sudo scripts/build.sh --from rootfs`, `--from customise`, `--from image`.

### Compositor
- Inside the image build (scripts/build.sh:432):
  `cargo build --release --locked $offline` (run in the chroot by build.sh).
- **Agents cannot build or test the compositor outside `scripts/build.sh`. Compositor PRs can only be validated with
  `cargo clippy` and unit tests unless the reviewer runs a full build. Say this in the final message of every
  compositor change (and in its PR, if one is opened).**
- `cargo test`: **NOT FOUND** in docs or CI (unit tests exist under `#[cfg(test)]` in 11 files of `compositor/src/`).
- Lint (scripts/lint.sh): `(cd compositor && cargo clippy --offline 2>&1 | tail -3)`

### Run the shell / an app without building (README.md)
```sh
pip install PySide6
python3 shell/huginn_shell.py --preview         # add --light, --realm bifrost, --open cc
python3 apps/huginn_app.py files                # or mail, music, code, clips, tempo, easel, settings…
python3 apps/huginn_app.py music --demo         # with sample content
```

### Tests
- Headless smoke test, all apps or named ones (scripts/ci-smoke.py docstring):
  `python3 scripts/ci-smoke.py [app …]`
- One suite, as CI runs it (.github/workflows/huginn-os.yml, job `tests`; `$t` = suite name, `.` = repo root):
  `QT_QPA_PLATFORM=offscreen python3 scripts/tests/$t.py .`
  CI runs exactly these suites: `check_image_test a11y_test office_round1_test sheets_grid_test sheets_formula_ui slides_motion_test leftovers_round1_test leftovers_round2_test capstone_round1_test compositor_hw_colour_test included_test code_intellisense_test code_speed_test code_grammars_test osupdate_test compositor_round3_test tempo_plugin_host_test ship_test save_helper_test books_background_test writer_md_txt_keep_test office_inplace_test clips_projects_test`
- CI job `forge-core` (Forge's core, no Qt): it first checks that the runner's system Python can't import PySide6, then runs every
  `scripts/tests/forge_core_*_test.py` with plain `python3 <suite> .`; `forge_core_smoke_test` (a whole session against stand-in language
  and debugger servers) has a 30-second limit. New core tests join by their name. `forge_core_process_test` also compares the Qt loop when
  PySide6 is installed.
- Tests in `scripts/tests/` must **not** run as root (README.md "Tests"; e.g. `a11y_test.py` exits if euid 0).

### Running the smoke test on this Windows machine
WSL distro: Ubuntu 24.04.5 LTS (noble), Python 3.12.3. Venv: `/mnt/c/Users/Valkyri/Documents/GitHub/HuginnOS/.venv`
(built like CI: `python3 -m venv --system-site-packages .venv && .venv/bin/pip install --require-hashes -r scripts/ci-smoke-requirements.txt`).
From Windows, one line (passed `5 of 5 fine` on 2026-12-06; swap `fonts` for any app key, or drop it for all apps):
`wsl bash -lc 'cd /mnt/c/Users/Valkyri/Documents/GitHub/HuginnOS && QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/ci-smoke.py fonts'`
Headless only. `--preview` (a visible window) also needs the xcb packages, which are not installed here (sudo needs a password):
`sudo apt install -y libxkbcommon-x11-0 libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 libxcb-xkb1`

When running Clips tests in this WSL environment, the 2 missing-file checks in round 5 ("not found: says to drop it on the window" and "dropping the file picks up where it left off" in `clips_round5_test.py`) may fail because the file search scans the entire Windows C: drive. This is an environmental quirk, not a regression. Verify baseline if unsure, but do not block a push on these 2 specific checks.

### Lint
- Everything (ruff + shellcheck + clippy; each skipped if not installed): `scripts/lint.sh`
- What CI enforces (job `lint`):
  `ruff check --no-cache apps shell tokens scripts config/overlay` (the version pinned in `scripts/ci-lint-requirements.txt`),
  then
  `flake8 --select=F --extend-ignore=F541 --exclude=__pycache__ apps shell tokens scripts`
  plus `bash -n` / `sh -n` on `config/hooks/*.sh scripts/*.sh config/overlay/usr/bin/* config/overlay/usr/libexec/* config/overlay/usr/libexec/*/*`.
- Ruff alone (scripts/lint.sh): `ruff check --no-cache apps shell scripts config/overlay`
- **There is no formatter.** ruff.toml: "Formatting is not checked: the code's own layout (aligned trailing comments,
  lines to 160) is kept by hand." Never run `ruff format`, `black`, `rustfmt`, `cargo fmt`, `qmlformat` or similar.

## 4. Ownership boundaries

**Imports are not ownership. Editing `apps/qml/Btn.qml` from a Clips task is a scope violation even if Clips is the
only visible consumer. Shared components are read-only to workers.**

### ARCHITECT-ONLY (only the ARCHITECT edits these)
- Compositor core: `compositor/**`, `third_party/**`
- Shell architecture: `shell/**`
- Shared libraries: `apps/huginn_app.py`; every shared module and system/security module listed in §2;
  every non-page file in `apps/qml/`; `apps/data/**`; `tokens/**`; `qt/**`; `gtk/**`
- Build system: `scripts/*.sh`, `scripts/*.py`, `scripts/ci-*-requirements.txt`, `config/**`, `ruff.toml`,
  `.github/**`, `.gitignore`
- Packaging / release: `prebuilt/**`, `patches/**`, `native/**`, `config/update.conf`, `config/package-lists/**`,
  `config/overlay/usr/share/applications/*.desktop`
- Generated artwork sources: `shaders/**`, `pointers/**`, `branding/**`
- `apps/shots/**` (PROPOSED — confirm; §10)
- Project docs: `README.md`, `docs/**`

### WORKER-SAFE (one app per task)
"Worker-safe" here means files that only that app uses. These apps still **import** shared modules (`huginn_shell.make_theme`,
`huginn_live`, `apps/qml` components). Workers may use those modules but must not change them. If a fix needs a
change to an ARCHITECT path, stop and report it (see §8).

| App (APPS key) | Files a worker may edit |
|---|---|
| animate (Flipbook) | `apps/huginn_animate.py`, `apps/huginn_animate_{doc,export,fill,lipsync,starters}.py`, `apps/qml/Animate.qml` |
| clips | `apps/huginn_clips.py`, `apps/huginn_clips_{choose,drag,edits}.py`, `apps/qml/Clips.qml` |
| easel | `apps/huginn_easel.py`, `apps/huginn_easel_drop.py`, `apps/huginn_easel_more.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`, `apps/qml/EaselPlaces.qml`. `huginn_handoff` (Clips) uses `huginn_easel.open_any`, `save_easel` and `export`: keep those names and what they do |
| tempo | `apps/huginn_tempo.py`, `apps/huginn_tempo_{drag,edit,editor,engine,game,lv2}.py`, `apps/qml/Tempo.qml`, `apps/qml/TempoEditor.qml`, `apps/qml/TempoGameFolder.qml`, `apps/qml/TempoWords.qml` |
| writer + sheets + slides (one unit) | `apps/huginn_{writer,writer_drop,docx,review,ooxml,sendmail,sheets,sheet_engine,sheet_checks,sheet_pictures,sheet_rules,xlsx,slides,slides_model,pptx}.py`, `apps/qml/{Writer,Sheets,SheetPicture,Slides,SlideFace}.qml` |
| code (Forge) | `apps/huginn_code.py` (keep its public names stable; a forwarder only, §2), `apps/forge_qml/**`, `apps/forge_gtk/**`, `apps/huginn_code_{ai,deck,more,studio,tests}.py`, `apps/huginn_{budgets,emmet,extensions,debug,notebook,nb_kernel,remote,shipping,lsp_tcp,textmate}.py`, `apps/qml/{Code,CodePlaces,CodeFolderBtn,NotebookView}.qml` |
| feeds | `apps/huginn_feeds.py`, `apps/qml/Feeds.qml` |
| fonts | `apps/huginn_fonts.py`, `apps/qml/Fonts.qml` |
| money | `apps/huginn_money.py`, `apps/qml/Money.qml` |
| messages | `apps/huginn_messages.py`, `apps/qml/Messages.qml` |
| machines (Hangar) | `apps/huginn_machines.py`, `apps/qml/Machines.qml` |
| scan | `apps/huginn_scan.py`, `apps/qml/Scan.qml` |
| lens (Look Up) | `apps/huginn_lens.py`, `apps/qml/Lens.qml` |
| monitor (Lookout) | `apps/huginn_monitor.py`, `apps/qml/Monitor.qml` |
| gamemode | `apps/huginn_gamemode.py`, `apps/qml/GameMode.qml` (do not change the D-Bus calls it makes; see §5) |
| help | `apps/huginn_help.py`, `apps/qml/Help.qml`, `apps/help/**` |

Plus, for any of the apps above: **new** files `scripts/tests/<app>_*_test.py` / `<app>_*_ui.py`.

**Office contract.** `huginn_office` is ARCHITECT (§2): Notes, Photos and Documents (`huginn_app_*.py`) use its
`demo_folder` and `write_atomic`. Files' thumbnails (`FileThumb` in `huginn_app_thumbs.py`) import four Office modules, so an
Office worker must keep these names and their behaviour stable: `huginn_sheets.read_hsheet` (returns `(sheets, front)`; `names` and `left_out` are optional lists it fills),
`huginn_xlsx.read` (returns `(sheets, dropped)`), `huginn_sheet_engine.Book` (`.sheets`, `.raw`, `.value`) with
`col_name`, `scalar` and `text`, and `huginn_slides_model.upgrade`, `slide_w`, `SLIDE_H` and `paint_slide`. `files_thumbs_safe_test`
covers what a hostile file could do to them, not how they look: run it and `python3 scripts/ci-smoke.py files`, and say that the
thumbnails' looks weren't checked beyond that.

**Forge and Games.** Forge, Games and Godot Manager share `apps/forge_core/{godot,build,game,godot_link,godot_scene}.py` (ARCHITECT, like all of
`forge_core`). Games resolves bug reports through `forge_core.game.project_for_report` (`huginn_gametesting`); Godot Manager's window object is
`forge_qml/godot_qt.py`; First Start and the installer run `forge_core/godot.py` isolated (`python3 -I`). The Qt classes (`Builder`, `Lines`,
`GameLink`, `GameSide`, `BugReports`, `SceneSide`, `GodotManager`) are in `forge_qml/*_qt.py`.

**QML-only work** on apps whose backend is a file split from `apps/huginn_app.py`, `apps/huginn_app_*.py` (files, calendar, store, music, video, notes,
photos, documents, calculator, clock, terminal, screenshot, archives): a worker may edit only that app's page
(`apps/qml/<Page>.qml`). Backend changes go to the ARCHITECT.

Not worker-safe: every app not listed above (settings, installer, store, games, godot, devices, phone, print, maps, podcasts, books,
translate, passwords, contacts, weather, backup, disks, camera, recorder, sharing, authenticator, characters,
shortcuts, privacy, reminders, welcome, mail). Their backends are shared modules (`huginn_more`, `huginn_extra`, …) or
security-sensitive.

## 5. Architectural invariants

1. **How apps register.** An app is a key in `APPS = {key: (title, "Page.qml")}` plus a branch in `main()`
   that builds its `backend`. Adding, renaming or removing an app is an ARCHITECT change.
   *apps/huginn_app.py (`APPS`, `main()`)*
2. **What the QML context provides.** Every app page can use the context properties `Backend`, `Theme`, `Settings`,
   `Picker`, `LiveIsland`, `Mpris`, `demo`, `startPage`, `startHidden`, `osLogo`. Pages must not assume anything
   else. Do not rename these. *apps/huginn_app.py (`main()`)*
3. **Custom QML types** are registered with `qmlRegisterType(Class, "Huginn.<App>", 1, 0, "<Type>")` inside the
   app's branch of `main()`. *apps/huginn_app.py (`main()`)*
4. **Every app must support `--demo` and `--shot PNG`** and start with no errors when `QT_QPA_PLATFORM=offscreen`. CI
   fails on any line matching `.qml:<n>`, `Traceback`, `ReferenceError`, `TypeError`, `is not a type`,
   `Cannot assign`, `No module`, and needs a picture larger than 2,000 bytes. *scripts/ci-smoke.py (`PROBLEM`, `run`)*
5. **Apps and QML are installed flat.** build.sh copies `apps/*.py`, `apps/qml/*.qml` and `apps/qml/*.png`, with no
   subfolders. New code in a subfolder will not ship, so what is split out of `huginn_app.py` goes in `huginn_app_<name>.py` beside it. QML file names must be unique within `apps/qml/`.
   Forge is the exception: build.sh and Software Update both install the regular `.py` files of `apps/forge_core/`, `apps/forge_qml/` and
   `apps/forge_gtk/` under `/usr/share/huginn-apps/`, keeping subfolders, at mode 0755, skipping symbolic links and `__pycache__`
   (`huginn_osupdate.install_forge`, used by both). QML files stay flat. A full ISO with this hasn't been built yet (backlog 175; commits a164116 and 2f97ec0).
   *scripts/build.sh:519-521 (same for shell at 513-515)*
6. **Each app's identity is `huginn-<key>` everywhere**: process name, `setDesktopFileName`, the `.desktop` file
   `config/overlay/usr/share/applications/huginn-<key>.desktop` with
   `Exec=python3 /usr/share/huginn-apps/huginn_app.py <key>` and `StartupWMClass=huginn-<key>`.
   *apps/huginn_app.py (`main()`); config/overlay/usr/share/applications/huginn-calculator.desktop*
7. **Colours and shapes come only from `tokens/tokens.json`**, turned into KDE, GTK, Qt and QML theme files by
   `tokens/gen_theme.py`. No hard-coded palette in apps or the shell. *docs/notes.md:47-48; tokens/gen_theme.py docstring*
8. **The compositor's D-Bus interface is fixed.** It answers as `org.huginn.Compositor` at `/org/huginn/Compositor`, kept
   compatible with the old preview compositor so `huginn_sessiond.py` works unchanged. It signals
   `org.huginn.Shell` and `org.huginn.Session.Key`. Names, methods and signatures must not change without updating every
   caller (shell, sessiond, portal, apps). *compositor/src/dbus.rs:1-12; shell/huginn_compositor.py:37-45*
9. **The compositor's D-Bus runs on its own thread.** Calls that need compositor state go to the event loop over a calloop channel,
   with a reply wait of at most 1 s. Never touch compositor state from the bus thread. *compositor/src/dbus.rs:11-12*
10. **Smithay comes from `third_party/smithay`** (a path dependency, patched) and builds with `--locked`. `Cargo.lock` must
    match. Never switch to a crates.io Smithay. *compositor/Cargo.toml; scripts/build.sh:432*
11. **Prebuilt binaries are tied to their source hash.** `prebuilt/huginn-compositor.for` records a hash of
    `compositor/` + `third_party/smithay/`. If the sources change, Software Update stops shipping the compositor
    until the ARCHITECT rebuilds the prebuilt copy. The same holds for `huginn-qt.for` (qt/) and `huginn-gtk.for` (gtk/).
    *apps/huginn_osupdate.py:451-466, 903-962*
12. **`stable` is the update channel, and `huginn-os` is its copy.** Only `.github/workflows/promote.yml`, started by the human, moves them,
    both at once and only forwards. A system follows the repository and branch in its own `/usr/share/huginn-os/SOURCE`. An update
    can't change the repository, and can change the branch only as `ALLOWED_MOVES` says (`huginn-os` to `stable`).
    `config/update.conf` still says `branch: huginn-os`: the human decides when that changes (docs/notes.md, "Releases"). Don't edit it.
    Updates are not signed: "this trusts GitHub and whoever can push to that branch". Every Python file must compile
    or the update is refused. *config/update.conf; apps/huginn_osupdate.py (`keep_origin`, `hold_origin`)*
13. **Python lint rules are deliberate.** `ruff.toml` selects F, E9, B, S, PLE. Each ignored rule has a written reason.
    Don't add a rule ignore or a bare `# noqa` without a comment saying why. Lines may be up to 160 characters. *ruff.toml*
14. **Tests are plain scripts.** They take the repo root as the first argument (`scripts/tests/<t>.py .`), use `assert`,
    and refuse to run as root. *scripts/tests/a11y_test.py header; ruff.toml S101 note*

## 6. Definition of done (every change)

- **Plain English.** Every task's plan and every completion report must contain a plain-English paragraph written for
  a non-programmer, stating: what the change does, what the user-visible effect is (before and after), and what was
  tested. The technical spec belongs below it, for the agent. If a non-programmer cannot read the plain-English
  paragraph and understand what changed, the task is not done. Example: "In plain English: this makes a spreadsheet
  formula like =2^3^2 give 64 instead of 512. Excel and LibreOffice both give 64, so Huginn now matches them. Before
  this, any formula with two ^ symbols in a row computed the wrong answer."
- [ ] Only files inside your assigned paths changed (`git diff --stat` shows nothing else).
- [ ] `python3 scripts/ci-smoke.py <your-app>` passes (and `python3 scripts/ci-smoke.py` with no arguments if you touched
      anything QML-shared — ARCHITECT only).
- [ ] Every `scripts/tests/<your-app>_*` suite passes, plus any CI suite that covers your app (§3), run as
      `QT_QPA_PLATFORM=offscreen python3 scripts/tests/<t>.py .`.
- [ ] Bug fixes come with a test in `scripts/tests/`, or your final message says why a test isn't practical.
- [ ] The CI flake8 command passes; `scripts/lint.sh` shows no new findings for your files.
- [ ] Compositor changes (ARCHITECT): `cargo clippy --offline` is clean and the compositor's unit tests pass. Your
      final message states the §3 compositor limitation and says that `prebuilt/` is now stale, or rebuilds it.
- [ ] Docs: your final message (and the PR description, if you open one) says what changed and **what was and wasn't
      tested, and where** (offscreen, VM, hardware), in the style of `docs/notes.md`. The ARCHITECT folds it into
      `docs/notes.md`.
- [ ] Diff ≤ ~400 changed lines (excluding generated or binary files). Split larger work.
- [ ] No unrelated formatting changes: no reflowing, re-aligning comments, reordering imports or whitespace edits outside the lines
      you changed. No formatter runs (§3).
- [ ] No new dependencies (pip, apt package lists, crates) unless the ARCHITECT approves them.

### Readable code (mandatory, everywhere)

The human's rule of 2026-12-13, for all code: compositor, shell, apps and scripts. The ARCHITECT sends work back that breaks
it, even when every test passes.

- **No monoliths.** New work goes in a module with one job, not at the end of a huge file. If a feature can only be added
  safely by splitting a large file first, do the split first, as a commit of its own that changes no behaviour.
  `apps/` and `shell/` ship without subfolders (§5, item 5), so for now split into files beside each other that share a prefix
  (`huginn_clips_export.py`). A real subpackage needs `scripts/build.sh` and `huginn_osupdate.py` changed first (ARCHITECT).
- **Comments say why.** Explain the intent, the limits and the trade-offs. Don't repeat what the line already says.
- **No clever tricks.** No dense one-liners, obscure syntax or unexplained numbers: name them. Someone new to the project,
  or a new AI model, should follow it on first reading.
- **Docs are part of the task.** A new module or a changed structure updates this file (§2, §4) and `docs/`. A worker who may
  not edit those gives the exact text in the final message, and the ARCHITECT adds it before the task counts as done.
- **Old code** is brought up to this as it's worked on. Don't rewrite files a task doesn't need.

### New features

- A feature comes with a test that fails without it, and no quick hacks: if the right way is bigger than the task, stop and say so.
- Say in the final message what the feature can now read, run, download or send, and how that is kept safe.

### One system, not fifty apps

The human's direction of 2026-12-13: Sunna OS should feel like one product. Before building something an app needs, look for
the shared one below and use it. If it can't do the job, say what is missing: extending it is ARCHITECT work, and a second one
isn't built inside an app.

| Need | The one to use |
|---|---|
| Open a file, choose a folder, ask where to save | `Picker` in QML (`huginn_picker.py`: `open`, `openMany`, `openFolder`, `save`), which asks the desktop portal (`huginn_portal.py`). `save` writes nothing: the app does, through `huginn_store`, to exactly the path it gets |
| Choose a colour, or pick one off the screen | `ColourPanel` in QML, with `huginn_colour_panel.Colours` as the backend's `colours`. It asks the portal's `PickColor` |
| Copy and paste, and the history | The system clipboard; `huginn_clipboard.py` keeps the history |
| A picture of the screen | Screenshot, or the portal's `Screenshot` for an app that needs one |
| Tell the person something | Notifications (`org.freedesktop.Notifications`, served by `huginn_sessiond.py`) |
| Show work going on (export, timer, call) | `LiveIsland` (`huginn_live.py`, `org.huginn.Live`) |
| Colours and sizes of the interface | `Theme` (`tokens/tokens.json`) |
| Let people find things | Search everything (`shell/huginn_search.py`) |
| Drag something out, read what is dropped | `DragOut` in QML (`apps/qml/DragOut.qml`, `huginn_dragout.py`), and `huginn_dropin.py`, which treats every dropped file as untrusted |
| Edit something in another app and get it back | `huginn_handoff.Handoff`: a private working copy, every saved version checked as untrusted, the original never changed |
| Show words | `Label`, which is plain text. Words from outside (names, subjects, titles) are never given `Text.StyledText` or `RichText` |

- **Between programs, D-Bus carries requests and small facts**, never pictures, sound or video. Those go as a file, or a file
  handle. A picture a frame over the bus would make the whole desktop stutter.
- **A new D-Bus method is a door.** Say who may call it and check what it's given. Nothing it does may need more trust than the
  caller has, and sandboxed apps come through the portal. Document it beside its interface, and give it a test.
- An app still works when the other side isn't there: the shell restarting or a service stopped isn't an error for the person.
- A tool that is part of the work itself is the app's own: Easel's eyedropper reads its layers, which the screen can't show.

## 7. Branches, commits and PRs

- Integration branch: `dev`. `main` is unused and nothing pulls from it.
- Agents may push completed work directly to `dev`. PRs are optional, not required.
- **Agents never push to `stable` or `huginn-os`, and never start `promote.yml`.** The human promotes a commit, once its checks
  have passed, with `gh workflow run promote.yml -f sha=<full commit id>` (or Actions › Promote to stable on GitHub).
- Promotion is refused when `prebuilt/` doesn't match its sources (§5, invariant 11), so say in your final message when it's stale.
- Urgent fixes go to `dev` like everything else. Only when `dev` holds unchecked work, and the task says so: branch `hotfix/<name>`
  from `stable`, push that branch, and the human promotes it. Afterwards `stable` is merged back into `dev` (a merge, not a rebase).
- A new deeper test that must not break again goes in `.github/promote-suites.txt`: propose the line in your final message.
- This repo is a personal-use OS: the human accepts update-channel risk. The rule that matters is the completion gate in §8.
- Kepler names the branch; it must contain the app key. Do not rename branches Kepler created.
- Commit subject, as the history does it: `<Area>: <what changed, in plain words>`, e.g.
  `Forge: search and going places as VS Code does`, `Compositor: colour profiles in the display hardware…`.
  Use the app's own name (Forge, Easel, Tempo…). Blank line, then a `- ` bullet list of the changes.
- One logical change per commit. Don't amend or force-push a branch someone else has reviewed.

## 8. Rules for parallel agents

1. **One app per task.** A task names one app key (or the office unit) and the paths from §4.
2. **One worktree per agent**, on its own branch. Never share a worktree; never `cd` into another agent's.
3. **Never edit outside your assigned paths.** That includes "small" fixes to shared QML, `huginn_app.py`,
   `tokens/`, or CI. If you need one, stop and report: the file, the change, and why.
4. **Push to `dev` only when the task is complete.** Never push mid-task, never push checkpoint commits, never
   push a branch you are still editing. If the task is unfinished, commit to your branch and stop.
   Before pushing, read your inbox and act on any pending messages. If the inbox contains an instruction to wait, or
   to add something to the commit body first, do not push until that is done.
5. **Before pushing, run `python3 scripts/ci-smoke.py <app>` and include the output in your final message.** If it
   fails, do not push — report the failure instead.
   ARCHITECT work outside a single app has its own gate, with the same rule (output in the final message; if it fails
   or can't be run, don't push):
   - Shared app code (`apps/huginn_app.py`, shared modules, shared `apps/qml/` components, `tokens/`): run
     `python3 scripts/ci-smoke.py` with no arguments, which covers every app.
   - Shell (`shell/`): `python3 scripts/ci-smoke.py` with no arguments. It always opens the shell, so this also
     covers the apps that use its theme.
   - Compositor (`compositor/`, `third_party/smithay/`): `(cd compositor && cargo clippy --offline)` and the
     compositor's unit tests (see §3 and §10 on `cargo test`), plus the §3 limitation in the final message.
   - Build and config (`scripts/`, `config/`, `.github/`): the CI lint commands from §3 (flake8 and the shell
     syntax loop).
6. **Never merge another agent's branch and never close PRs.**
7. **Never commit generated or binary output**: `prebuilt/`, `out/`, `work/`, `vendor/`, screenshots in
   `apps/shots/` or `docs/screenshots/`, icon or wallpaper regenerations.
   Exception: `apps/forge_gtk/vendor/codemirror/*.js` is a versioned bundle; update via documented build command, do not edit by hand.
   So is the GTK trial's `apps/forge_gtk/trial/dist/` (rebuilt by `apps/forge_gtk/trial/build.sh`; its README holds the SHA-256s).
8. **Don't run `scripts/build.sh`, `00-host-setup.sh` or anything with `sudo`** unless the task says so. They need root
   and change the host.
9. **Rebase onto the latest `dev` immediately before pushing**, then run the gate (item 5) again on the rebased
   tree. If the rebase conflicts in a file you don't own, stop and report it. If the push is rejected because
   someone pushed first, rebase and run the gate again. Never force-push `dev`, `stable` or `huginn-os`.
10. If two tasks seem to need the same file, the second agent stops and reports. Don't coordinate edits yourselves.
11. When a test is known to fail on the baseline, the baseline comparison result must be recorded in the commit body
    before pushing. Do not push based on the failure count alone.

## 9. Known gaps: what agents cannot claim to have validated

Say exactly where something was run. Never write "tested" for a case below unless you actually ran it.

- **Real hardware**: this build has not been tested on a real PC (README "Where it stands"). Not covered by any VM:
  a real graphics card, Wi-Fi, Bluetooth, a TPM, speakers, a camera, waking from sleep (docs/notes.md:2682-2683).
- **The compositor is never built or tested in CI**, and agents cannot build it outside `scripts/build.sh` (§3).
- **CI smoke test = drawing only.** `ci-smoke.py` opens each app in `--demo`, renders one picture and checks the logs.
  Nothing is clicked, typed or played (docs/notes.md:99-101).
- **Only 22 of ~135 suites run in CI.** `*_real_check.py`, `*_fuzz.py`, `*_ui.py` and most `*_test.py` scripts run
  only by hand, many only inside a built system.
- **Package lists** are checked against Ubuntu 26.04 only when someone starts the `packages` job by hand.
- **Updates in practice**: the update path was tested end-to-end in a VM (2026-11-29), not on hardware. A stale
  `prebuilt/` silently stops the compositor from updating (§5, invariant 11).
- **Per-app limits** are listed in `docs/notes.md` ("Not yet" columns; e.g. Flathub installs, media playback,
  Wayland screen capture, camera/microphone with real devices). Read your app's section before claiming anything works.
- **NumPy apps in a VM** (Clips, Easel, Machines, Photos, Scan, Tempo) need `OPENBLAS_CORETYPE=Nehalem` on QEMU's
  generic CPU (docs/notes.md:2683-2686). A failure there is not necessarily your bug.
- **Online services** (OpenStreetMap, Open-Meteo, Flathub, Open VSX, Google/Microsoft OAuth) are not reachable in CI.
- clips_round6_test.py requires ffmpeg 7.1+ for two IAMF audio checks. On systems with ffmpeg 6.x (Ubuntu 24.04 stock), the two checks fail rather than skip. A failure there is not a regression in your change.
- The WSL venv on this Windows machine has no OpenCV (`cv2`). Without it Easel draws blurs and outlines its fallback way, so the
  check in `easel_round17_test.py` that the old layer styles (shadow, glow, outlines, colour overlay, inner shadow) come out
  exactly as before fails there; it passes on the newer Ubuntu with OpenCV, and on this machine today's Easel draws the same as
  the Easel that made the stored answers (backlog item 12). The check stays strict on purpose: don't loosen it, and don't treat
  this failure as a regression. Select Subject also needs OpenCV, so it can't be tested with that venv either.

## 10. Open questions for the human

1. **Resolved (checked with grep on 2026-12-11, including imports inside functions).** `huginn_code` is imported by
   `huginn_app.py` (the `code` branch), `huginn_code_ai` and `huginn_code_game`. `huginn_packages` and `huginn_code_tests`
   only name it in a docstring. `huginn_code_game` is also imported by `huginn_gametesting` (Games), so it is ARCHITECT (§4,
   "Forge and Games"). `huginn_office` is used by Notes, Photos and Documents, so it moved to ARCHITECT, and Files'
   thumbnails rely on four Office modules (§4, "Office contract"). Every `apps/*.py` module is now in §2 or §4. Still not
   covered: imports built from strings at run time, and `scripts/tests/`.
2. **The shared-QML rule** ("any `apps/qml` file that isn't a page in `APPS`") is a heuristic. Some files may belong to one
   app: `MapPane` (Maps), `PlayerBar` (Music), `Set*.qml` (Settings).
3. **Borderline worker-safe apps.** Monitor (it imports sessiond, settings and the autostart modules) and Game Mode (it calls the
   compositor over D-Bus) are listed as worker-safe with a caveat. Sharing, Phone and Devices are ARCHITECT because they touch remote access or hardware.
4. **`apps/shots/` — PROPOSED — confirm: ARCHITECT-only.** Verified: no code reads it, and neither build.sh nor Software
   Update ships it. Its purpose is unverified; it may be stale screenshots that belong in `docs/screenshots/` or can be deleted.
5. **`apps/data/lumas/` and `apps/data/grammars/`** are each read by one app only: Clips (`apps/huginn_clips.py:37`) and
   Code (`apps/huginn_textmate.py:26`). They stay ARCHITECT because all of `apps/data/` ships through Software Update,
   and `grammars/` is third-party content under its own licence. PROPOSED — confirm, or hand each to its app's worker.
6. **`apps/help/`** holds help pages for many apps (e.g. `code.md`). PROPOSED — confirm: only the Help worker edits it,
   and other app workers put help text in their final message.
7. **The ~400-line change limit, "no new dependencies" and the final-message-to-notes.md flow** are new policy, not repo
   practice. History lands large "round" commits.
8. **Who writes `docs/notes.md`.** Made ARCHITECT-only to avoid conflicts in one 587 KB file. Workers could append
    their own section instead.
9. **Standalone compositor build and `cargo test`** are undocumented. Confirm whether `cd compositor && cargo build`/`cargo test`
    works off the build host; it needs the system libraries in `scripts/build.sh:406`.
10. **flake8's pinned version** is in `scripts/ci-lint-requirements.txt`, which wasn't read. Local runs may differ from CI.
11. **The per-app gaps in §9 cite `docs/notes.md` lines 63–101** (Phase 1). Later sections may have since tested some of them.
12. **Stale references in the repo:** `compositor/Cargo.toml` mentions a top-level `LICENSE.md` that doesn't exist, and
    `docs/notes.md:52` mentions a `mockups/` folder that doesn't exist.
13. **The commit-subject convention** comes from the latest 10 commits only.
14. **The "no `sudo`" rule in §8** is added policy, not stated in the repo.
15. **The ARCHITECT completion gates (§8 item 5), "rebase and re-run the gate before pushing" and "never force-push
    `dev`, `stable` or `huginn-os`" (§8 item 9)** are added policy. The compositor gate depends on a Rust toolchain being present (see item 9 above).
16. **Line numbers are from `huginn-os` at commit `4aea306`** (2026-12-06, "Forge round 5") and will drift.
