# Keeping Forge responsive in GTK

A slow repository can hold up the current window. GTK should use the asynchronous calls below so typing and scrolling can continue. These are the calls identified through step 3, sections 1 to 3.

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
| search_files.py list_files via folders.py, quickOpen and apps/forge_qml/code_actions.py _project_modules | git ls-files per uncached repository | 20 | `list_files_async` or `workspace.quickOpen_async` |
| search_files.py search_files via apps/forge_qml/code_edits.py references fallback | rg --json or Python search with git ls-files | No overall rg timeout, 5 for cleanup, 20 for ls-files | `search_files_async`. Project search and symbol indexing already use workers. |
| project.py _trash_file via remove and discard of new files | gio trash when the system Trash helper is absent, then Git refresh | 20 plus refresh | `workspace.remove_async` or `git_async("discard", rel)` |

Settings and palette data launch no subprocess. The window's reveal command starts Files detached.
