# Keeping Forge responsive in GTK

A slow repository can hold up the current window. GTK should use the asynchronous calls below so typing and scrolling can continue. These are the calls identified through step 3, sections 1 to 7.

Times are seconds per child process. They add up across files, folders and commands. The QML window keeps its synchronous results. The asynchronous forms run the blocking operation in a worker and deliver results through `loop.post`. Keep tab edits, prompts and window updates on the loop thread.

In the tables, `git_async(name, ...)` means `workspace.git_async(name, ..., callback=done)`. Pass the same arguments as the synchronous method, except that `_marks` takes the tab index in the asynchronous form. The document controller still supplies save and reload. Paths are relative to `apps/forge_core/` unless noted.

## Git

| Call site | Child process | Timeout (s) | GTK entry point |
|---|---|---|---|
| git.py `_git_status`, `_status_of` via `refreshGit` and `_other_repos` | git status, rev-parse --show-toplevel per root | 15, 5 | `git_async("refreshGit")` |
| git.py `_marks` on open, save, reload and Git changes | git show HEAD, diff -U0, ls-files, rev-parse | 10, 10, 5, 5 | `git_async("_marks", index)` |
| git.py `diff` | git diff | 15 | `git_async("diff", rel, staged)` |
| git.py `_git_do` from stage, unstage, stageAll, discard, commit and commitAll | git add, restore or commit, followed by refresh and marks. commitAll runs add and commit separately | 30 each plus refresh and marks | `git_async` with the caller's name and arguments |
| vcs.py `switchBranch`, `newBranch`, `deleteBranch`, `initRepo` via `_git_do` | git switch, switch -c, branch -d or init. newBranch first runs check-ref-format | 30 each plus refresh and marks, 5 for validation | `git_async` with the caller's name and arguments |
| vcs.py `branches` | git for-each-ref | 10 | `git_async("branches")` |
| git_history.py `blame`, `history`, `commitRows` | git blame, log, show | 20 each | `git_async` with the caller's name and arguments |
| git_history.py `commitInfo` | git show metadata and show --numstat | 10 each | `git_async("commitInfo", sha)` |

## Git LFS and Perforce

These calls in vcs.py use `apps/huginn_vcs.py`. For every row use `git_async` with the public method name and arguments.

| Call site | Child process | Timeout (s) | GTK operation |
|---|---|---|---|
| setUpLfs | git lfs install, track, git add .gitattributes | 30, 30 per group, 10 | setUpLfs |
| lockFile, unlockFile, claimFile and _claim_now | git lfs lock or unlock, or p4 edit | 30 for LFS, 60 for p4 | lockFile, unlockFile or claimFile |
| p4Do, p4Submit, p4Reconcile, p4Diff | p4 action, submit, reconcile, diff | 60, 3600, 600, 60 | p4Do, p4Submit, p4Reconcile or p4Diff |
| _vcs_refresh(wait=True) after setup, lock, unlock, claim, p4Do, submit or applied reconcile | git lfs ls-files, locks --verify, fallback locks and locks --local | 30, 30, 30, 10 | The asynchronous operations above schedule a background refresh. For a separate refresh use `refreshLocks()`. |
| Same refresh in Perforce projects | p4 info, fstat, changes | 15, 60, 60 | Same background refresh |

Claim on edit, LFS downloads, p4Sync and Git pull and push already use workers. Keep their completion events asynchronous.

## Projects and search

| Call site | Child process | Timeout (s) | GTK entry point |
|---|---|---|---|
| project.py openFolder and folders.py addFolder, removeFolder, _set_active, _follow | Git refresh after changing the active root | 15 and 5 per root | `openFolder_async`, `addFolder_async`, `removeFolder_async`, `set_active_async` for the selected root |
| search_files.py list_files via folders.py, quickOpen and lsp_actions.py _project_modules | git ls-files per uncached repository | 20 | `list_files_async` or `workspace.quickOpen_async` or `workspace.quickFixes_async` |
| search_files.py search_files via lsp_edits.py references fallback | rg --json or Python search with git ls-files | No overall rg timeout, 5 for cleanup, 20 for ls-files | `workspace.references_async` uses `search_files_async`. Project search and symbol indexing already use workers. |
| project.py _trash_file via remove and discard of new files | gio trash when the system Trash helper is absent, then Git refresh | 20 plus refresh | `workspace.remove_async` or `git_async("discard", rel)` |

Settings and palette data launch no subprocess. The window's reveal command starts Files detached.

## Studio and debugging

| Call site | What can block | Seconds | GTK entry point |
|---|---|---|---|
| studio.py saveGit via write_identity | git config --global user.name and user.email, then optional git lfs install --skip-repo | 10 each for config, 30 for LFS | `Studio.saveGit_async` |
| studio.py newProject via create_project and huginn_code_studio | git init -q -b main | 30 | `Studio.newProject_async` |
| debug_commands.py startDebug via huginn_debug.adapter_for | Python import of debugpy or gdb --version, sometimes a second GDB check in native_for | 10 each | `debug_probes.adapter_for_async` |
| debug_commands.py debugGame via unreal_for | gdb --version | 10 | `debug_probes.unreal_for_async` |
| launch.py _launch | Python import of debugpy or gdb --version | 10 | `debug_probes.has_debugpy_async` or `debug_probes.native_for_async` |
| launch.py attachTo and _attach via attach_for | Python import of debugpy or gdb --version | 10 | `debug_probes.attach_for_async` |
| debug_commands.py _place_paths | SSH pwd for an uncached relative remote root | 15 | `debug_probes.remote_home_async` |
| debug_commands.py _debug_start | Check GDB or import debugpy via SSH or container exec | 15 | `debug_probes.remote_probe_async` |

Pass the results of debugger probes back to the session on the loop thread. Local socket checks can also wait up to 0.25 seconds for the GDScript language server and 0.3 seconds for the Godot debugger. `debug_probes.godot_for_async` covers the latter.

## Project assistant, remote folders, containers and shipping

| Call site | What can block | Seconds | GTK entry point |
|---|---|---|---|
| project_ai.py ask via _context and _all_files | git ls-files when building the project file list | 20 per repository | `workspace.project.ask_async` |
| remote.py remoteConnect and _remote_check on an existing or newly ready mount | Git refresh when opening the folder | See Git above | `workspace.remoteConnect_async` uses `openFolder_async` |
| remote.py remoteDisconnect via unmount | fusermount3, fusermount or umount | 20 | `workspace.remoteDisconnect_async` |
| containers.py _box_found when opening or switching projects | Docker or Podman Compose version on first use, then inspect | 10 each | `openFolder_async` or the asynchronous folder operations call `_box_found(threaded=True)` |
| containers.py _get_container via describe_container | Docker or Podman Compose version on a cache miss | 10 | `workspace.container_info_async` |
| containers.py containerOpen and _box_check | Compose version on first use, inspect during startup and polling | 10 each | `workspace.containerOpen_async` also runs subsequent inspections off-loop |
| containers.py containerStop when reconstructing a Compose command | Compose version on first use | 10 | `workspace.containerStop_async`. The stop command itself already runs asynchronously. |
| shipping.py refresh via read_release and huginn_ship.default_notes | git cat-file, describe and log when release notes are absent | 20 each | `workspace.ship.refresh_async` |

Notebook kernels, test discovery and test runs, Deck pairing and status queries already run outside the UI thread. The terminal handles interactive login. Shipping still sends uploads to the build runner.
