# Product plan: the Pro apps (Clips, Tempo, Easel, Forge)

Started 2026-12-13. The goal: tools good enough that a working studio can leave Adobe, on a system stable enough to use
every day. Stability and security come before speed. The rules for the work are in `AGENTS.md` §6.

## Order

1. **Foundation.** An ISO built from `dev` boots, installs, signs in, saves a password and unlocks on the test computer, and
   the open High-severity items in `backlog.md` are cleared. Nothing below starts before this.
2. **Measure.** Time what people wait for in Clips, Tempo and Easel, on the test computer. This decides what moves to Rust.
3. **One Rust module, all the way through** (Tempo's live mix): built by `build.sh`, shipped by Software Update, tested in CI.
4. **The rest of the heavy code**, in the order the measurements give, with features beside it where the files don't meet.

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
