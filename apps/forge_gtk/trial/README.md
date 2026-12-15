# Forge GTK trial · G0

This development snapshot includes the package check and editor bundle. The GTK window and guided tests are pending. Copy the whole directory together, including dist/. The existing Forge app is unchanged.

## Check the local machine

Run `python3 forge_trial.py --preflight` in this folder with the system Python. This reads the local package cache and loads the four required typelibs. It installs nothing. Each invocation replaces trial-results.md and trial-results.json in this folder. Keep a copy of any previous run. Unmeasured rows carry no verdict.

For the eventual cold launch, use the first launch after boot. T3 needs a physical keyboard. Hold a printable key for about 20 seconds, then type a sentence normally. Fewer than 300 GTK key events leave T3 unmeasured. WSLg runs are development checks only.

## Verify or rebuild

- Run `python3 tools/check.py` for local file, protocol, comparison and report checks. It deliberately removes one keyword class and expects the comparison to reject it.
- The bundle needs no Node installation at runtime. For a Linux x86-64 rebuild, unpack the official node-v24.24.0-linux-x64.tar.xz under ~/.local after verifying SHA-256 `e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17`. Run `sh build.sh`. It downloads the locked npm dependencies into a temporary directory with install scripts disabled. See dist/README.md for versions, licences and hashes.
- To regenerate the reference in a clean checkout, use the repository Qt environment and run `python tools/reference.py "$(git rev-parse HEAD)"`. This overwrites reference.json and src/keywords.json. Review both and rebuild if the keywords changed. The bench uses the checked-in reference and needs no Qt.
- The comparison uses one-based lines and zero-based, end-exclusive columns. The fixed sample uses ASCII so Qt and CodeMirror offsets agree. StringName, NodePath and raw string prefixes can be coloured as part of a string where Qt left the prefix plain. Other differences fail the comparison.
