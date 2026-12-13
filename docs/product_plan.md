# Product plan: the Pro apps (Clips, Tempo, Easel, Forge)

Started 2026-12-13. The goal: tools good enough that a working studio can leave Adobe, on a system stable enough to use
every day. Stability and security come before speed. The rules for the work are in `AGENTS.md` §6.

## Order

1. **Foundation.** An ISO built from `dev` boots, installs, signs in, saves a password and unlocks on the test computer, and
   the open High-severity items in `backlog.md` are cleared. Only step 2 runs beside this (the human, 2026-12-13); the rest waits.
2. **One system** (the wave described below).
3. **Measure.** Time what people wait for in Clips, Tempo and Easel, on the test computer. This decides what moves to Rust.
4. **One Rust module, all the way through** (Tempo's live mix): built by `build.sh`, shipped by Software Update, tested in CI.
5. **The rest of the heavy code**, in the order the measurements give, with features beside it where the files don't meet.

## The first wave: one system

The goal is a Mac's kind of togetherness, on Linux. Read from the code on 2026-12-13, before the work. **All four steps below were done the same day** (docs/notes.md, "Integration wave"):

| Part | Before | What was to do |
|---|---|---|
| Quick search | There: Search everything (Super+Space) finds apps, files, settings, sums, tabs | Let the Pro apps offer their projects and commands |
| Notification centre | There: one server, banners, a week's history in the Control Centre | Check that every app uses it |
| File picker | One Open window, through the portal. The portal has a Save window, but no Sunna app uses it: they save under a name typed in the app | Add saving to `Picker`, and use it wherever an app asks where to save |
| Screenshot, clipboard history | One of each | Check for stray ones |
| Colour picker | The portal picks one off the screen. Apps have their own colour panels | One shared colour panel, with the theme's colours and recent colours in it |
| Drag and drop | Files, the desktop and the dock's stacks drag out. Clips, Tempo, Mail, Music, Video and others take files | Photos, Easel, Clips, Tempo and Screenshot can't drag out. Dropping a picture on Easel, Writer or Sheets opens a file instead of adding it to the work (Slides adds it) |
| Moving work between apps | Through files, by hand | "Edit in Easel" and "Edit in Tempo" from Clips, which updates when the edit is saved |

Order:
1. **Drag and drop**, as one shared part in `apps/qml/` that apps plug into, then each Pro app.
2. **One colour panel**, with the system's colours, used first by Easel, then Clips, Flipbook and the office apps.
3. **Edit in…** between Clips, Easel and Tempo.
4. **Search** into the Pro apps' projects.

Started 2026-12-13 at the human's word, while the ISO built from `06c6421` is tested on the test computer. **If a critical fault
comes back from there, the wave stops**: each agent commits what it has to its own branch, pushes nothing, and works on the fault.

Who does what, so that no two agents need the same file:

| Lane | Work | Files |
|---|---|---|
| Claude | Drag and drop, the colour panel and "Edit in" (all done 2026-12-13), then the last typed paths | A new shared part in `apps/qml/`, `GlassWindow.qml`, the Pro apps' pages |
| Codex | Finding projects | `apps/huginn_projects.py`, `shell/huginn_search.py` |
| Antigravity | Tests that try to break each finished step, and stray second copies of the shared services | `scripts/tests/` |

Limits that hold for every step:
- **D-Bus carries requests and file paths, never pictures, sound or video.**
- **Every new way in gets a security check before it's pushed**: who may use it, what it's given, and what a hostile file, path or
  program could do with it. The commit says what was checked, and a test tries the hostile cases.
- If a file and watching it for changes is enough, no new D-Bus method is added.

This comes before measuring and the Rust work.

## What does the heavy work today

| App | The work | Done by | Rust? |
|---|---|---|---|
| Clips | Playing and exporting video | MLT, a C library (Kdenlive and Shotcut use it) | No: it's already compiled code, and replacing it means writing a video engine. Only Clips' own picture effects in Python are candidates |
| Tempo | Instruments, effects and the mix | Python with numpy and scipy, a block at a time (`huginn_tempo_engine.py`) | Yes, first: sound has a deadline, and Python can't promise to meet one |
| Easel | Putting layers together | Qt's painter (C++) | Only if measuring shows it |
| Easel | Brushes, filters, selections | numpy, Pillow and OpenCV | The slow ones, after Tempo |

## How a Rust module fits in

- PyO3 modules. The Python keeps its names and the QML doesn't change.
- The old Python stays until the Rust gives the same result, checked by a test that runs both on the same projects. Songs and
  pictures people already made must come out the same.
- `unsafe` Rust only with a comment saying why it's sound. Memory safety covers our code, not MLT, Qt, FluidSynth or plugins.
- Before the first one: `build.sh` has to compile it, Software Update has to carry a ready-built copy tied to its source and to
  Python's version, CI has to build and test it, and each new crate needs the ARCHITECT's approval.

## Forge and Godot

Forge's stability comes first: its open items in `backlog.md`, then splitting `huginn_code.py` (8,700 lines) into modules.
Godot gets a check on the test computer: install, open a project, edit, run, export, and play the export.

## Files to split before features go in them

`huginn_code.py` (8,700 lines), `huginn_clips.py` (6,400), `huginn_easel_ui.py` (6,200), `huginn_tempo.py` (4,300).
