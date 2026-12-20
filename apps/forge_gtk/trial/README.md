# Forge GTK trial ? G0

Copy the entire trial folder, including dist/, to a writable location. The existing Forge app is unchanged. No repository checkout, Qt environment, Node installation or network connection is needed on the bench.

## Run on GNOME Wayland

After boot, open a terminal in the copied folder and run `python3 forge_trial.py --all` with system Python. Keep the terminal open. The kit checks the local package cache and loads Gtk, Adw, WebKit and Vte before opening a window. It installs nothing. For just the package check use `python3 forge_trial.py --preflight`. Both commands replace trial-results.md and trial-results.json. Save earlier reports elsewhere first.

1. Confirm a cold start only on the first launch after boot. Let the six startup windows open and close. Use the next window for the guided checks.
2. Read the prompts in the terminal. Use Alt+Tab to return to the editor without moving the caret. Hold x for about 20 seconds, then type a sentence when asked. Use plain printable keys without corrections. Fewer than 300 GTK events, a missing phase or unmatched changes leave T3 unmeasured.
3. Leave the editor alone for the two-minute memory sample, 200 completion lists and 100 switches. The tab bar becomes clickable for the hand checks.
4. Record the active layout. Follow each shortcut prompt once, including the focus steps. The palette stub changes the status line and Save flushes pending changes without writing a source file. Answer y or n with an optional note. A failed shortcut or input case stops the run for a human decision.
5. Use GNOME's emoji picker, IBus Pinyin and Mozc or Anthy. Check composition at the caret and the final characters. Then turn on Orca for the line and character checks. Restore your usual settings afterwards.

Return both reports. They include package versions, process memory, timings, layout, actions, observations and short input samples. Use only the requested sample text. WSLg is for development only. Redirected input skips operator checks and cannot confirm a cold start.

## Timing conventions

- Every launch starts a new Python process. The timer starts immediately before spawning it. The page reports ready and then the first animation frame for the attached state. GTK records the following frame's after-paint signal. Tab switches use the same end point.
- Typing runs from each GTK event timestamp through the after-paint callback. A key-to-handler offset outside 0–1,000 ms leaves T3 unmeasured. The JSON keeps the frame start and any available presentation time for diagnosis. The page separately reports keydown to requestAnimationFrame. Run `python3 tools/check_timing.py` to replay boundary cases in a temporary folder.
- Memory uses decimal MB and includes every descendant of the trial process, including sandbox launchers. PSS coverage is reported separately.
- Completion starts with Date.now at wants and ends at GTK after-paint following the visible list's animation frame. The page and host use the same Linux wall clock. The report includes the in-page duration as a cross-check. Percentiles use nearest rank.

## Verify or rebuild

- Run `python3 tools/check.py` for local file, protocol, comparison and report checks. It deliberately removes one keyword class and expects the comparison to reject it.
- Run `python3 tools/check_guided.py` on a machine with the typelibs for shortcut and input failure replays. These exercise the stopping rules in temporary reports.
- The bundle needs no Node installation at runtime. For a Linux x86-64 rebuild, unpack the official node-v24.24.0-linux-x64.tar.xz under ~/.local after verifying SHA-256 `e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17`. Run `sh build.sh`. It downloads the locked npm dependencies into a temporary directory with install scripts disabled. See dist/README.md for versions, licences and hashes.
- To regenerate the reference in a clean checkout, use the repository Qt environment and run `python tools/reference.py "$(git rev-parse HEAD)"`. This overwrites reference.json and src/keywords.json. Review both and rebuild if the keywords changed. The bench uses the checked-in reference and needs no Qt.
- The comparison uses one-based lines and zero-based, end-exclusive columns. The fixed sample uses ASCII so Qt and CodeMirror offsets agree. StringName, NodePath and raw string prefixes can be coloured as part of a string where Qt left the prefix plain. Other differences fail the comparison.
