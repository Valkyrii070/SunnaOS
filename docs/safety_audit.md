# Sunna OS — Data Loss and Security Audit

- Date: 2026-12-11
- Branch and commit audited: `huginn-os` at `efd8296` ("Docs: backlog — item 53 (licence) done")
- Scope: every file write, database use, settings save, and network request in `apps/`, `shell/`, and `compositor/`
- Status: report only. No code was changed for this audit.

## In plain English

In plain English: Sunna OS already has one very good way to save files, and your most important documents use it, so a crash during a normal save in Writer, Sheets, Slides, Forge, Notes, Clips, Flipbook, or Tempo leaves either the whole old file or the whole new file. The risk is everywhere that good method is not used. Before this audit, the picture was: system updates are not signed, so anyone who can push to the update branch can put software with full control on every installed computer; three helper programs that Forge downloads are run without checking their fingerprint, and one of them later receives your Steam password; a code-helper program can rewrite files outside your project without asking; calendar and contacts can silently lose an edit when sync runs at the same moment; and many smaller settings files, photo histories, backups, and screen layouts can be wiped back to empty by a power cut at the wrong second. After fixes are applied, the user-visible effect should be that nothing changes on screen, but a crash, a power cut, or two things saving at once can no longer quietly destroy work. What was tested: this was careful code reading only. Nothing was run, nothing was clicked or typed, the compositor was not built, and no finding was reproduced on hardware or in a virtual machine. Every line number below was read in the source, and every Critical claim was re-read by a second auditor who tried to prove it wrong. All six Critical claims survived that check.

## Result at a glance

| Severity | Count | Meaning |
|---|---|---|
| Critical | 6 | Fix before anything else. Remote code, stolen passwords, or silent rewrite of files outside a project. |
| High | 39 | Real loss of documents, settings, photos, or secrets in a crash, power cut, or race. |
| Medium | 30 | Smaller losses, freezes, or privacy leaks. Worth fixing in planned batches. |
| Safe patterns | 12 | Things verified to be done correctly. Listed so fixes copy them instead of inventing new methods. |

Numbering note: findings keep their audit working numbers F01 to F88. There is no F45, because that slot was an empty placeholder in the working papers. High findings are therefore F07 to F44 plus F46, which is 39 findings. Medium findings are F47 to F76. Safe patterns are F77 to F88.

### Fix these five first

1. **F01 — Sign system updates.** Today an update is trusted because it came from GitHub over HTTPS. Anyone who can push to `huginn-os` ships code that runs as root on every machine.
2. **F02 to F04 — Check downloaded helper programs before running them.** Butler, steamcmd, and netcoredbg are downloaded and run with no fingerprint check. Steamcmd is worst, because you later type your Steam password and guard code into it.
3. **F05 and F06 — Stop language servers writing anywhere.** A language server can name any closed file on disk and Forge writes it at once. Anything listening on Godot port 6005 is also trusted as Godot.
4. **F17 — Lock calendar and contacts during sync.** An edit made while sync lands can silently vanish or revert. Notes get a conflict copy. Calendar and contacts do not.
5. **F31 — Force copies and backups to disk before deleting the old copy.** A move to another drive or a finished backup can report success and then lose the file in a power cut, because nothing forced the data to disk first.

## How the audit was done

The codebase was split into eight reading areas, each read separately, then checked by an adversarial critic and merged:

1. Office and creative apps (Writer, Sheets, Slides, Clips, Easel, Flipbook, Tempo, Photos editing) — 31 files.
2. Forge and the games build chain — 27 files.
3. System and security apps (vault, accounts, PAM, polkit, sign-in, session, updates, snapshots, installer, sync, settings, portals).
4. The app host `apps/huginn_app.py` and shared persistence modules — 22 files.
5. Every network request and download in `apps/*.py` (about 400 search hits, each real call site read).
6. All 18 `shell/*.py` files plus `shell/qml/*.qml`.
7. The Rust compositor — 37 `.rs` files in `compositor/src/`, plus `Cargo.toml` and `main.rs`. `src/dbus.rs` was read in full (847 lines).
8. Cross-cutting sweep for threads, locks, temporary files, and permissions over `apps/*.py` and `shell/*.py` (about 190 thread sites, about 95 temporary-file hits, about 150 permission hits).

Search was used only to find candidates. Every cited body was then opened and read, and line numbers come from that read. The critic re-read every Critical citation plus its neighbours and searched for missed corners (`QSaveFile`, `QSettings` sync, `pickle`, `marshal`, `shell=True`, secrets in logs, core dumps, keyring use, autostart writes). The parent session then spot-checked the decisive claims a third time in the current tree: the atomic helper in `apps/huginn_store.py:61-125`, the unsigned-update statement and HTTPS guard in `apps/huginn_osupdate.py:21-22,88-101`, the unverified butler run in `apps/huginn_ship.py:396-444`, the language-server edit path at `apps/huginn_code.py:962,7295`, and the compositor's in-place `fs::write` sites with no `sync_all` anywhere in `compositor/src/`. All spot-checks agreed with the findings below.

### What was inventoried

- **The one good save method.** `apps/huginn_store.py` provides `write_bytes`, `write_text`, and `write_json`: unique temporary file beside the target, permissions set before content, flush and `fsync`, `os.replace`, then folder `fsync`. Its `read_json` moves a damaged file aside as `.damaged-<time>` instead of treating it as empty. Most findings below are places that bypass this helper. Two corrections to common assumptions: `apps/huginn_office.py` defines no `write_atomic`, and `Clips.write_atomic` at `apps/huginn_clips.py:2516-2519` is only an alias for the `huginn_store` helper. See F77.
- **Settings and state.** State is JSON files, not `QSettings`. Only three `QSettings` uses exist in the whole tree (Animate, Tempo Editor, and one read-only shell lookup; see F68). There is no `QSaveFile` and no `pickle` anywhere. In the shared-persistence area alone there are 31 atomic-helper call sites, 6 bespoke part-then-replace sites (atomic rename but mostly no `fsync`), and about 30 direct truncate-in-place writes, of which about 12 overwrite the only copy of existing state.
- **Databases.** Only four `sqlite3.connect` sites exist, and none sets `journal_mode`, `busy_timeout`, or `synchronous` (see F42). All queries are parameterised. One unsafe `marshal.load` exists (F72). The only YAML load is `safe_load`.
- **Network.** There is no `requests` library use in `apps/`. Traffic is `urllib` with default TLS verification on, plus mail and sync libraries. The two `CERT_NONE` sites both compare the certificate by hand afterwards and are safe (F80). Nothing in `shell/` talks to the internet itself. The compositor has no HTTP client; its network surface is D-Bus, the Wayland socket, XWayland, and the RDP listener.
- **Compositor writes.** The complete persistent write inventory is three JSON files (`displays.json`, `input.json`, `places.json`), raw capture files, and two runtime marker files. There is no atomic-write helper in Rust at all: no `sync_all`, no `sync_data`, no `fsync`, no tempfile, and no rename in `compositor/src/` (see F39).

### Severity scale

- **Critical:** plaintext credentials or vault material on disk; non-atomic overwrite of a user document, vault, account store, or update path where a crash destroys the only copy; or remote code fetched and run without a signature or fingerprint check.
- **High:** non-atomic settings, state, or database writes; unlocked concurrent writers to one resource; sensitive temporary files; missing `fsync` on important data; or blocking synchronous input and output on the user-interface thread for large saves.
- **Medium:** missing error handling around a write, no backup copy, check-then-act races, or smaller permission, logging, or freeze risks.

### Limits of this audit

This is static code reading. Nothing was executed, so no finding was reproduced. The compositor cannot be built or tested outside `scripts/build.sh` (see `AGENTS.md` section 3), so compositor verdicts are reading only and `prebuilt/` is unaffected by this report. QML remote loading, library-internal traffic (matrix-nio with aiohttp, Argos Translate downloads), the browser's own networking (a separate repository), and PackageKit or Flatpak signature checks inside those systems were not audited line by line. The full list of uninspected corners is in "What was not checked" at the end. Treat those as unknown, not as safe.

---

## Critical findings (6)

### F01 — Critical — Security — System updates are not signed

- **Where:** `apps/huginn_osupdate.py:21-22`, `apps/huginn_osupdate.py:88-101`, `apps/huginn_osupdate.py:258-277`, `apps/huginn_osupdate.py:775-809`, `apps/huginn_osupdate.py:1097-1104` — `fetch`, `check_kit`, `stage`, `apply`. Confirmed by the critic.
- **What the code does:** Updates are fetched over HTTPS with default TLS verification, but they are not signed. The module header says so in plain words at lines 21 to 22. The staging code fetches a codeload tarball by a commit hash supplied by the GitHub API. The kit check only proves that files exist and that Python compiles. The tree is then installed as root, its own updater and theme generator are executed, and its update hooks run under `sh`. Ready-built binaries are checked only against `.for` hashes inside the same unsigned tree. The HTTPS-only rule in `fetch` is also skipped when `HUGINN_OSUPDATE_TEST` is set in the environment.
- **What could go wrong:** Anyone who can push to the `huginn-os` branch, or who takes over that GitHub account, ships code that runs as root to every installed machine. There is no second check that can say no.
- **Fix:** Sign the tree or a per-file manifest with an offline key. Verify the signature before unpacking. Refuse unsigned trees. Gate the test-environment HTTPS bypass so it cannot apply on an installed system. See also F07 for the browser update and F08 for the update source itself.

### F02 — Critical — Security — Butler is downloaded and run with no fingerprint check

- **Where:** `apps/huginn_ship.py:396-444` — `get_butler` and `_fetch`. Confirmed by the critic.
- **What the code does:** The butler address is a mutable latest-version endpoint. `_fetch` at lines 441 to 444 is a bare `urllib.request.urlopen` with no scheme or host allow-list. The code then extracts the zip, marks files executable with mode `0o755`, and runs the unverified download with `subprocess.run([part/butler, version])` at line 412 to prove that it works. There is no pinned hash.
- **What could go wrong:** If the download host or account is compromised, the replacement program runs as you at check time. Later it uploads games with your itch.io login, so it can steal that login as well.
- **Fix:** Pin a version and a SHA-256 fingerprint in this repository. Verify before extracting. Enforce HTTPS and the expected host in `_fetch`. Never run a download as its own integrity test. The pinned-hash pattern already exists in F81.

### F03 — Critical — Security — Steamcmd is downloaded with no fingerprint check, then given live passwords

- **Where:** `apps/huginn_ship.py:421-444` — `get_steamcmd` and `_fetch`. Confirmed Critical by the critic.
- **What the code does:** The Valve tarball is fetched through the same unchecked `_fetch`, silently truncated at 400 MiB, and checked only for a `steamcmd.sh` name and safe paths. There is no checksum. The script is then marked executable and installed.
- **What could go wrong:** A substituted steamcmd is the very program you later type your Steam password and Steam Guard code into. It can harvest both and keep working normally, so you would never notice.
- **Fix:** Pin the Valve tarball SHA-256. Enforce HTTPS and the Steam content host in `_fetch`. Reject oversize downloads with a clear message instead of truncating them.

### F04 — Critical — Security — Netcoredbg is downloaded and run with no fingerprint check

- **Where:** `apps/huginn_debug.py:124-169` — `get_netcoredbg`. Confirmed by the critic.
- **What the code does:** The debugger comes from a mutable latest-release address through `huginn_ship._fetch`. It is only name-checked and path-checked. It is then marked executable and run with `--version` as the install test. There is no hash or version pin.
- **What could go wrong:** Whoever can replace that GitHub release file gets code execution as you as soon as C# debugging is enabled.
- **Fix:** Pin a versioned release and record its SHA-256 in source. Verify before unpacking. Drop the run-it-to-check-it step and check the file type or version text without executing it.

### F05 — Critical — Security — A language server can rewrite any file on disk

- **Where:** `apps/huginn_code.py:962-965`, `apps/huginn_code.py:7295-7341`, `apps/huginn_code.py:7524-7531`, `apps/huginn_code_more.py:769-795` — `LspClient._handle` and `Code.apply_edits`. Confirmed by the critic.
- **What the code does:** An unsolicited `workspace/applyEdit` request is answered as applied and true. `apply_edits` writes any server-named closed-file path at once through `huginn_store`. There is no workspace-root check, no prompt, and no changed-on-disk check. The version history is only a partial net, because it keeps nothing over 2 MB and swallows errors.
- **What could go wrong:** A malicious or buggy language server can silently rewrite files outside your project. Shell start-up files and SSH configuration are obvious targets, because changing them gives lasting control.
- **Fix:** Confine edits to workspace roots. Open outside files as dirty tabs or ask first. Use the same changed-on-disk check as a normal save. Refuse the edit when no history copy could be kept. See also F13 and F14, which decide which servers get this power.

### F06 — Critical — Security — Anything listening on Godot port 6005 is trusted as Godot

- **Where:** `apps/huginn_code.py:86-88`, `apps/huginn_code.py:5668-5758`, `apps/huginn_lsp_tcp.py:18-23`, `apps/huginn_lsp_tcp.py:57-120`, `apps/huginn_lsp_tcp.py:152-155` — `_client_for`, `LANGS`, `_lsp_open`. Confirmed by the critic.
- **What the code does:** When anything listens on `127.0.0.1:6005`, a bare connect test is the only gate. The `/proc` ownership proof in `listener_is` is used only for a Godot that Forge started itself. Forge then sends the full text of open GDScript files to that listener, and replies can become edits under F05. Loopback-only is enforced at `huginn_lsp_tcp.py:152`, but loopback still includes every local user and process.
- **What could go wrong:** Any local program can grab port 6005 first, receive your source code, and answer with edits that Forge writes to disk.
- **Fix:** Verify that the port 6005 listener is a same-user Godot through `/proc` socket ownership before connecting. Safer still, always start Godot on a fresh free port. The ownership-proof pattern already exists in F82.

---

## High findings (39)

### F07 — High — Security — Browser updates are not signed

- **Where:** `apps/huginn_updates.py:317-354`, `apps/huginn_updates.py:80-88` — `install_huginn`, `fetch`.
- **What the code does:** The browser tarball is fetched by an API-supplied commit hash, compile-checked, and made the running browser by replace and symlink. There is no signature check. The previous version is kept for rollback, which limits damage but does not prevent it.
- **What could go wrong:** A pushed or compromised browser commit runs as you with access to passwords and sessions that the browser sees.
- **Fix:** Apply the same signed-update verification as F01 before swapping the current browser.

### F08 — High — Security — An update can redirect all future updates

- **Where:** `apps/huginn_osupdate.py:130-143`, `apps/huginn_osupdate.py:280-283`, `apps/huginn_osupdate.py:875-883` — `channel`, `write_source`, `apply`. New finding by the critic.
- **What the code does:** The repository and branch are read from the fetched tree's `config/update.conf`, constrained only to an HTTPS `github.com` owner and name shape. Apply then writes that repository and branch into the root-owned source file used for every future update.
- **What could go wrong:** One bad update permanently points the computer at an attacker-chosen GitHub repository. Every later update then comes from the attacker, even after the first problem is noticed.
- **Fix:** Pin the update origin in a file that updates cannot rewrite. Require a signed channel change for any move, and show any change to the user before it takes effect.

### F09 — High — Data Loss — Update file installs skip the disk flush

- **Where:** `apps/huginn_osupdate.py:645-653`, `apps/huginn_osupdate.py:686`, `apps/huginn_release.py:738`, `apps/huginn_release.py:751-753` — `_put` file branch, reused for apt sources.
- **What the code does:** Files are copied to a predictable `.huginn-part` sibling, then permissions are set and the file is replaced. There is no `fsync` of the file or the folder. The bytes branch in the same module correctly uses `huginn_store`, so the safe method is already there.
- **What could go wrong:** A power cut just after an update can leave a system Python, QML, or systemd file empty or stale. The machine may then fail to reach the sign-in screen.
- **Fix:** Stream through an unpredictable `mkstemp` name with file `fsync`, `os.replace`, and folder `fsync`, exactly as `huginn_store` does.

### F10 — High — Data Loss — First start rewrites the boot file list in place

- **Where:** `apps/huginn_first_start.py:253-264` — `windows_step` `/etc/fstab` update.
- **What the code does:** `/etc/fstab` is updated as root by reading it and writing it back in place with `Path.write_text`. There is no temporary file, no `fsync`, and no backup.
- **What could go wrong:** A power cut in that instant leaves an empty or half-written `fstab`. The installed system may then not boot.
- **Fix:** Write through a temporary file in `/etc` with `fsync`, `os.replace`, and folder `fsync`. Keep an `fstab.bak` copy.

### F11 — High — Security — A custom AI address can leak the API key in clear text

- **Where:** `apps/huginn_ai.py:283-310` — `_endpoint`, `_open`.
- **What the code does:** Custom and Azure base addresses from configuration are fetched with no scheme check, although a comment promises HTTPS or this computer only. The API key travels in `Authorization` and `x-api-key` headers.
- **What could go wrong:** Pasting an `http` custom endpoint sends your API key plus up to 60,000 characters of prompts in clear text for anyone on the network path to read.
- **Fix:** Enforce HTTPS-or-loopback before sending. Reuse `secure_url` at `apps/huginn_messages.py:222-226`, which already does this correctly.

### F12 — High — Security — The AI panel checks file names for secrets, not file contents

- **Where:** `apps/huginn_code_ai.py:23-41`, `apps/huginn_code_ai.py:264-374`, `apps/huginn_code_ai.py:480-485` — `SECRET` filename pattern, `_look`, `_context`.
- **What the code does:** The only filter before code is sent to a model is a file-name pattern. File bodies, selections, and search lines are sent with no content scan. The note about what was sent appears only after the answer returns.
- **What could go wrong:** An API key inside an ordinary file such as `config.py` goes to the cloud provider unchanged, because the file name looks harmless.
- **Fix:** Add content-based secret detection and redaction before every cloud call. For non-local providers, show what will be sent before it is sent.

### F13 — High — Security — Language tools and translators install whatever is latest that day

- **Where:** `apps/huginn_code.py:3176-3208`, `apps/huginn_extra.py:1640-1659`, `apps/huginn_extra.py:1601-1604` — `addLanguage` worker, `add_translator`.
- **What the code does:** `npm install -g` and `dotnet tool install` use unpinned names with no integrity hash and no script blocking. The translator path installs large Python packages the same way, without hash requirements. Results are then started or imported as code.
- **What could go wrong:** Install scripts or wheels of whatever version is newest that day run as you. Language servers installed this way later gain the edit power in F05.
- **Fix:** Pin exact versions with hashes. Use registry integrity checks and block install scripts where allowed. Record what was installed so it can be removed or audited.

### F14 — High — Security — Opening a file starts its language server with no trust question

- **Where:** `apps/huginn_code.py:5681-5685`, `apps/huginn_code.py:5753-5758` — `_lsp_open`, `_client_for`.
- **What the code does:** Opening any file starts its language server and sends the file text. Ordinary servers get no trust check, although the Godot branch does gate starting Godot on a project.
- **What could go wrong:** Merely opening a file in a cloned project can start helpers that load project configuration, plugins, or build scripts before you ever press Build.
- **Fix:** Ask the workspace-trust question before starting a server for a project for the first time, as other editors do.

### F15 — High — Security — The sync master key can fall back to an unencrypted file

- **Where:** `apps/huginn_sync.py:332-346` — `KeyKeeper.save` fallback. The keyring path itself is safe; see F79.
- **What the code does:** When no secret-service keyring answers, the raw 256-bit sync group key is stored as hex in a file with mode `0o600`. It is not encrypted under any user password.
- **What could go wrong:** Anyone who obtains your home folder can unseal every synced device file, including synced password history, forever. Changing your sign-in password does not help, because the key does not depend on it.
- **Fix:** Prefer the keyring and say clearly when it is missing. Seal any file fallback under a vault or TPM-derived key, and warn that the fallback file is a master key.

### F16 — High — Security — Account redirects can carry passwords to a different organisation

- **Where:** `apps/huginn_accounts.py:106-133`, `apps/huginn_accounts.py:396-400` — `Web._site`, `Web.call`.
- **What the code does:** Redirect trust compares only the last two DNS labels. Hosts under a public suffix such as `co.uk` therefore count as one site. The `Authorization` header, holding a basic password or bearer token, is re-attached on such redirects.
- **What could go wrong:** A malicious account server can redirect to a different organisation that shares the same two labels and receive your OAuth token or app password.
- **Fix:** Compare registrable domains with a public-suffix list. Simpler and safer, drop `Authorization` on any cross-host redirect.

### F17 — High — Concurrency — Calendar and contacts lose edits when sync lands at the same moment

- **Where:** `apps/huginn_accounts.py:505-532`, `apps/huginn_accounts.py:553-566`, `apps/huginn_accounts.py:917-1000`, `apps/huginn_sync.py:514-595`, `apps/huginn_sync.py:868-873`, `apps/huginn_app.py:2651-2654`, `apps/huginn_app.py:2702-2712`, `apps/huginn_app.py:2932-2947`, `apps/huginn_more.py:832-838` — `merge_calendar`, `merge_contacts`, `Local.apply_calendar`, `apply_contacts`, `apply_settings`, `Calendar._save`, `_absorb`, `Contacts._keep`.
- **What the code does:** Shared calendar, contacts, and settings files are read, merged, and written from several processes. Each single write is atomic, but no lock covers the whole read-merge-write sequence. The sync cache is also written non-atomically after the merge commits. Calendar absorb only merges added identifiers, so edits to existing events revert.
- **What could go wrong:** An event or contact edited while sync lands can silently vanish or revert. No conflict copy is kept, although notes in the same system do keep conflict copies.
- **Fix:** Take one shared `flock` around read-merge-write in every writer, copying the alarms and reminders pattern in F82. Write the sync cache through `huginn_store` under the same lock.

### F18 — High — Concurrency — Shell settings overwrite each other across processes

- **Where:** `shell/huginn_shell.py:492-504`, `shell/huginn_shell.py:556-561`, `shell/huginn_shell.py:655-668`, `shell/huginn_today.py:151-157`, `shell/huginn_today.py:177-186`, `shell/huginn_today.py:411-417`, `shell/huginn_stacks.py:128-132`, `shell/huginn_stacks.py:251-284` — `Settings.set`, `_reload`, Today and Stacks reload and save.
- **What the code does:** Every process loads `settings.json` once into memory. A change writes the whole in-memory dictionary back without re-reading or locking. Today and Stacks repeat the same pattern against edits made in the Settings app.
- **What could go wrong:** Two near-simultaneous changes to different keys lose one change, even though each write is atomic. A setting you flipped silently reverts with no error.
- **Fix:** Re-read and merge inside the write under `flock`, or funnel all writers through one locked helper.

### F19 — High — Data Loss — Files and Drives delete each other's saved keys

- **Where:** `apps/huginn_app.py:369-376`, `apps/huginn_drives.py:164-177` — `Files._keep`, `huginn_drives.keep`, both on the same `files.json`.
- **What the code does:** `Files._keep` truncates the file in place with a fixed six-key dictionary that omits `keepDrives`, and swallows `OSError`. `drives.keep` falls back to an empty dictionary on a damaged read and writes back only `keepDrives`.
- **What could go wrong:** A power cut can truncate `files.json`. Even in normal use, either writer silently deletes the other's keys, so pinned folders, servers, or remembered drives disappear.
- **Fix:** Write through `huginn_store.write_json` while preserving unknown keys. Load through `read_json` so damage is kept and reported. Surface write failures instead of swallowing them.

### F20 — High — Data Loss — Photo favourites and edit history live in one fragile file

- **Where:** `apps/huginn_app.py:3531-3534`, `apps/huginn_app.py:3621-3626` — `Photos._keep` and its loader.
- **What the code does:** Favourites and the entire non-destructive edit history live only in `photos.json`, written in place with `write_text`. The loader treats a damaged file as no favourites.
- **What could go wrong:** A crash while starring a photo can truncate the only record of every favourite and every edit you have made.
- **Fix:** Write through `huginn_store.write_json`. Load through `read_json` so a damaged copy is kept and reported.

### F21 — High — Data Loss — A half-copied photo original can replace the good photo

- **Where:** `apps/huginn_photoedit.py:218-233`, `apps/huginn_photoedit.py:253-296`, `apps/huginn_photoedit.py:299-311` — `save_edit`, `still_ours`, `mark`, `revert`.
- **What the code does:** The first edit copies the original straight to its final kept-original path. `still_ours` returns true when the mark is missing or unreadable, so a partial keep is trusted on the next edit. The mark itself is a plain `write_text` after the replace. Revert shares a predictable temporary name with no lock.
- **What could go wrong:** An interrupted copy leaves a truncated kept original. The next edit renders from that broken copy and overwrites your good photo. The true original is then lost for good.
- **Fix:** Copy to a temporary file in the originals folder, `fsync`, verify size or hash, then `os.replace`. Write the mark through `huginn_store`. Lock per photo during edit and revert.

### F22 — High — Data Loss — The Office safety copy can itself be half-written

- **Where:** `apps/huginn_office.py:223-238` — `FileList._ensure_office_safety`.
- **What the code does:** The safety copy is made with `shutil.copyfile` directly to its final path. Later it is trusted merely because the path exists as a file.
- **What could go wrong:** A power cut during the copy leaves a half safety copy that is still trusted. The exact original Office file is then overwritten by the lossy converter with no good backup behind it.
- **Fix:** Copy to a temporary file in the same folder, `fsync`, verify size or hash, `os.replace`, then `fsync` the folder.

### F23 — High — Data Loss — Document and picture saves still skip the disk flush

- **Where:** `apps/huginn_docx.py:603-613`, `apps/huginn_xlsx.py:623-630`, `apps/huginn_pptx.py:719-726`, `apps/huginn_easel.py:2302-2325`, `apps/huginn_easel.py:2403-2431`, `apps/huginn_easel.py:2531-2562`, `apps/huginn_easel.py:2612-2638` — zip writers for docx, xlsx, pptx, and Easel formats and exports.
- **What the code does:** All write to a predictable part or saving name, then `os.replace`, with no `fsync` of file or folder. Most leave the temporary file behind on failure. Two Easel windows also share one saving name.
- **What could go wrong:** A power cut after a reported save can leave your only document, spreadsheet, deck, or picture empty or corrupt. A planted symlink at the predictable name is also followed.
- **Fix:** Use `mkstemp` in the target folder, `fsync` the file, `os.replace`, `fsync` the folder, and unlink the temporary file on failure. `huginn_store` and the PSD writer already do this; see F77 and F86. Note that native Office formats saved through `huginn_store` are safe; see F78. This finding is about the Microsoft-format and Easel paths that hand-roll the same steps without the flush.

### F24 — High — Data Loss — Easel saving freezes the window

- **Where:** `apps/huginn_easel_ui.py:705-744`, `apps/huginn_easel_ui.py:161-165`, `apps/huginn_easel_ui.py:781-799` — `Easel.save`, `saveAs`, and the 90-second autosave.
- **What the code does:** Saving runs on the user-interface thread and encodes every layer there. The otherwise good recovery autosave does the same every 90 seconds; see F85.
- **What could go wrong:** A large layered picture freezes the window for the whole save. That invites you to kill the app in the middle of writing.
- **Fix:** Snapshot the layers and save on a worker thread. Report completion back on the interface thread.

### F25 — High — Concurrency — Two windows on one project silently overwrite each other

- **Where:** `apps/huginn_clips.py:2579-2580`, `apps/huginn_clips.py:2735-2746`, `apps/huginn_animate.py:2143-2165`, `apps/huginn_animate.py:2193-2224`, `apps/huginn_tempo.py:521-532`, `apps/huginn_tempo.py:555-558` — `Clips._save_soon`, `_save_file`, `Flipbook.save`, `Tempo._write`, `_keep`.
- **What the code does:** Native saves are atomic through `huginn_store`, but there is no external-change stamp or lock, unlike Office. Untitled names are picked with existence loops.
- **What could go wrong:** Two windows on one project, animation, or song autosave whole files. The last writer silently wins and the other window's edits are lost.
- **Fix:** Hold an advisory lock on the project folder, or add the Office changed-on-disk stamp check before writing.

### F26 — High — Data Loss — The recording editor has no autosave

- **Where:** `apps/huginn_tempo_editor.py:152-186`, `apps/huginn_tempo_editor.py:497-535`, `apps/huginn_tempo_editor.py:545-585` — `Editor`, `_save`, `planCloseBackup`.
- **What the code does:** There is no autosave timer. Edits live only in memory and undo history until you save or a backup is made at close time. Saving itself is correctly done in the background; see F85 and F86.
- **What could go wrong:** A crash during a long editing session loses every edit since you opened the recording. Easel, Clips, and Flipbook do not have this gap.
- **Fix:** Write the close-backup staging copy at intervals while the work is dirty. Offer it on the next start.

### F27 — High — Data Loss — Forge fallback save can mangle a file with no backup

- **Where:** `apps/huginn_code.py:1043-1083`, `apps/huginn_code_more.py:769-795` — `Doc._in_place` fallback and `history_keep`.
- **What the code does:** On `PermissionError` the fallback ignores whether a history copy was kept, then writes and truncates directly over the only copy, with `fsync` but no atomic rename. History keeps nothing over 2 MB, although editing allows 8 MB. The Documents fallback at `apps/huginn_app.py:4118-4162` is safer because it restores the old bytes; see F78.
- **What could go wrong:** A crash, kill, or full disk during that write mangles the source file. For large files there may be no backup at all.
- **Fix:** Check the history result and refuse or warn when no backup was kept. Keep the fallback backup in the existing private stash area.

### F28 — High — Data Loss — AI apply and budgets rewrite files without protection

- **Where:** `apps/huginn_code_ai.py:554-594`, `apps/huginn_budgets.py:126-138` — `ProjectAI.apply` new-file branch, `budgets.add`.
- **What the code does:** AI apply checks that a file does not exist and later writes it with a truncating write. Budgets rewrites the whole budgets file the same way, with no atomic rename, no `fsync`, and no changed-on-disk check.
- **What could go wrong:** Clicking Apply can wipe a file created after the proposal was made. A crash while saving budgets destroys every frame budget in the project.
- **Fix:** Create new files with exclusive mode, then write through `huginn_store`. Write budgets through `huginn_store.write_text` with mode preservation, as a normal Forge save does.

### F29 — High — Data Loss — A failed extension update loses the working extension

- **Where:** `apps/huginn_extensions.py:106-169`, `apps/huginn_extensions.py:191-196` — install swap and `set_on`.
- **What the code does:** The swap renames the old extension aside and the new one in, with no `fsync`. The error handler deletes the new copy but never restores the old one, and a crash in the gap restores nothing. The aside name can collide within one process. The on and off list is rewritten non-atomically and corruption is read as empty.
- **What could go wrong:** One failed rename or crash loses the working extension entirely. A torn on and off list silently re-enables extensions you disabled.
- **Fix:** Restore the old copy on any failure. Use a unique aside suffix. `fsync` before and after the swap. Write the list through `huginn_store.write_json` and treat corruption as damaged, not empty.

### F30 — High — Concurrency — Steam settings can be written while Steam is running

- **Where:** `apps/huginn_games.py:1068-1100`, `apps/huginn_games.py:201-230`, `apps/huginn_games.py:1643-1652` — `_apply_steam`. Account switching itself is staged safely.
- **What the code does:** Whether Steam is running is checked on the interface thread, but the configuration writers run later on a background thread with no recheck and no busy guard. Repeated changes spawn overlapping read-modify-write passes.
- **What could go wrong:** Steam starting in the gap, or two overlapping passes, lose launch options or Proton choices you just set.
- **Fix:** Recheck inside the background work. Set a busy flag. Serialise all Steam configuration writes through one queue.

### F31 — High — Data Loss — Moves and backups report success before data reaches disk

- **Where:** `apps/huginn_app.py:1750-1762`, `apps/huginn_app.py:1814-1934`, `apps/huginn_more.py:1484-1566` — Files copy and move with transfer journal, Backup `make_backup`.
- **What the code does:** Copies stream to a unique part file and then replace, without `fsync`. Cross-drive moves then delete the source. Backups write without `fsync`, write checksums computed in memory with a plain write, rename the in-progress folder to finished, and prune older backups, still with nothing forced to disk. The transfer journal itself is good; see F85.
- **What could go wrong:** Power loss just after success can leave the destination empty while the original is already gone. A backup blessed as complete can be short or empty while the older good backup was already pruned.
- **Fix:** `fsync` each part file and its folder before deleting any source or pruning anything. Write checksums through `huginn_store`. `fsync` backup folders before the finished rename.

### F32 — High — Data Loss — Theme changes truncate central KDE settings

- **Where:** `apps/huginn_look.py:50-58`, `apps/huginn_look.py:82-95`, `apps/huginn_look.py:150-188` — `_ini`, `_apply_colours`.
- **What the code does:** Shared KDE and GTK settings files and the whole `kdeglobals` are rewritten with a bare truncate-first write. There is no temporary file, no `fsync`, and no lock, and failures are swallowed. Another writer in the same file correctly uses `huginn_store`.
- **What could go wrong:** Power loss during a theme switch can truncate central KDE settings for every app. Far more than colours reset, and nothing tells you it happened.
- **Fix:** Serialise to text and save through `huginn_store.write_text`. Report failure to the user.

### F33 — High — Security — Private text and screen images use guessable temporary names

- **Where:** `apps/huginn_extra.py:1731-1739`, `shell/huginn_system.py:68-71`, `shell/huginn_system.py:1111-1120`, `shell/huginn_compositor.py:437-445`, `compositor/src/capture.rs:407-430`, `apps/huginn_portal_ask.py:169-198` — Translate history save, shell busy flag, Python and Rust screen captures, portal captures.
- **What the code does:** Translate history is written first and only then restricted with `chmod 0o600`. Busy flags and portal captures use predictable names under the runtime folder or `/tmp`, with folders made at default permissions and no exclusive create. The Rust capture uses a `huginn-shot-{pid}-{n}` name with create-and-truncate, so it follows symlinks, and the mode applies only when the file is first created.
- **What could go wrong:** Private translated text and pictures of your screen sit briefly or permanently readable in shared `/tmp`. A link planted in advance at the guessable name can redirect a capture or flag write onto one of your own files.
- **Fix:** Write through `huginn_store` with mode `0o600` set before content. Use private `0o700` runtime subfolders with random `mkstemp` or exclusive-create names. Refuse bare `/tmp` fallbacks and delete captures after hand-off.

### F34 — High — Concurrency — Two snapshot creators can pick the same snapshot number

- **Where:** `apps/huginn_snapshots.py:154-215` — `create`, `auto`, `prune`.
- **What the code does:** The next restore-point number is the largest existing number plus one, with no file lock anywhere. The package hook and a manual create from Settings can run together as root.
- **What could go wrong:** Two creators pick the same number. One snapshot then fails, or pruning deletes a restore point that is still being written.
- **Fix:** Hold one `flock` across number allocation, the snapshot itself, the info write, and pruning.

### F35 — High — Data Loss — Clearing history deletes a live database piece by piece

- **Where:** `apps/huginn_settings.py:3587-3603` — `clear_history`.
- **What the code does:** KDE's live activity database, which uses write-ahead logging, is cleared by deleting the database file and then its `-wal` and `-shm` companions separately, while the daemon may still hold it open. The recent-files list is truncated in place in the same routine.
- **What could go wrong:** Deleting the pieces one by one can corrupt the recreated database. History can then be lost or come back in ways nobody can predict.
- **Fix:** Ask the daemon to clear its history over D-Bus, or stop it first. Write the recent-files list through `huginn_store`.

### F36 — High — Data Loss — Changing wallpaper deletes the old one before the new one is safe

- **Where:** `apps/huginn_settings.py:3301-3329` — `setWallpaper`.
- **What the code does:** On the user-interface thread, the code deletes every other kept wallpaper first. It then copies the new picture over the destination in place.
- **What could go wrong:** A crash or a full disk leaves no usable wallpaper at all, because the old ones are gone and the new one is truncated. Large copies also freeze Settings while they run.
- **Fix:** Copy to a temporary file, replace atomically, and only then delete the others. Do the copy off the interface thread.

### F37 — High — Data Loss — Small shell state files bypass the safe save used beside them

- **Where:** `shell/huginn_shell.py:1274-1334`, `shell/huginn_stacks.py:279-284`, `shell/huginn_today.py:411-417`, `shell/huginn_system.py:859-877` — `Apps.used`, `setPinned`, `Stacks._save`, `Today._save`, `System.removeWindowSet`.
- **What the code does:** Recent apps, dock pins, stacks, Today choices, and window-set removal all write directly in place with `write_text`. Sibling writers in the same files, for main settings, desktop icons, and saving a window set, correctly use `huginn_store`. Loaders silently fall back to defaults or an empty list when the file is corrupt.
- **What could go wrong:** A crash while pinning, restacking, or removing a layout resets your dock pins, recents, stacks, or Today choices. Removing one window set at the wrong moment can lose every saved window layout.
- **Fix:** Use `huginn_store.write_json` at every cited site, exactly as the sibling writers already do.

### F38 — High — Data Loss — Moving a file from a stack can silently overwrite another file

- **Where:** `shell/huginn_stacks.py:286-299`, `shell/huginn_stacks.py:328-380` — `Stacks.moveTo`, `dropInto`, and the opt-in old-file clearing.
- **What the code does:** A move goes straight to the destination name with no existence check, although rename in the same area refuses collisions. Separately, the clear-old option trashes Downloads by modification time every six hours with no prompt or notice.
- **What could go wrong:** Moving a file onto a same-named file silently destroys the existing document with no copy in the Bin. Wanted files with old timestamps can also vanish into the Bin unnoticed.
- **Fix:** Refuse or auto-rename on collision and tell the user. Give a notice for each clear-old run, or skip files that arrived recently even when their timestamp is old.

### F39 — High — Data Loss — The compositor saves screen and pointer settings with no crash protection

- **Where:** `compositor/src/displays.rs:36-41`, `compositor/src/displays.rs:278-284`, `compositor/src/input.rs:68-73`, `compositor/src/input.rs:150-158`, `compositor/src/places.rs:40-45`, `compositor/src/places.rs:216-228`, and the places tick in `compositor/src/huginn.rs`.
- **What the code does:** The compositor has no atomic-write helper at all. All three persistent writers use `fs::write` in place, with no temporary file, no flush to disk, no rename, and no lock. Errors are discarded or even reported as success. Readers treat corrupt JSON as empty. Window places clear their dirty flag before writing and are written again every fifth 400 ms tick, so a failed write is never retried.
- **What could go wrong:** Power loss silently forgets all screen arrangements and profiles, pointer settings, or window positions. Because failures are hidden, you cannot tell that a setting was never saved.
- **Fix:** Add one shared Rust helper that writes to a temporary file at mode `0o600`, flushes it, renames it, and flushes the folder. Clear the dirty flag only after success and return or log errors. This verdict is from code reading only, because the compositor cannot be built or tested outside `scripts/build.sh`. Any compositor change also makes `prebuilt/` stale until it is rebuilt; see `AGENTS.md` sections 3 and 5.

### F40 — High — Data Loss — Every screenshot stalls the whole desktop while it is written

- **Where:** `compositor/src/capture.rs:125-147`, `compositor/src/capture.rs:407-430`, `compositor/src/udev.rs:2895-2898` — `serve`, `save`.
- **What the code does:** Saving writes the whole raw frame, about 33 MB at 4K, on the single event-loop and drawing thread before the next frame is queued. A failed write leaves a partial file behind. The predictable-name half of this problem is F33.
- **What could go wrong:** Every screenshot or window-card capture freezes all drawing and input for the length of a multi-megabyte write.
- **Fix:** Hand the bytes to a worker thread or channel, or pass them through shared memory. Delete partial files on failure.

### F41 — High — Data Loss — Project-wide replace freezes Forge and can stop halfway

- **Where:** `apps/huginn_code.py:4402-4437` — `replaceAll`.
- **What the code does:** The slot loops over every planned file on the user-interface thread. Each file gets a history copy and a save with a disk flush. Failures are reported only at the end.
- **What could go wrong:** A project-wide replace freezes the window for the whole run. Killing the frozen app leaves the replace half applied across the tree.
- **Fix:** Move closed-file writes to a worker with progress and cancellation. Keep the per-file atomic save and changed-on-disk check.

### F42 — High — Concurrency — Mail and reminder databases have no busy handling

- **Where:** `apps/huginn_mail.py:669-721`, `apps/huginn_mail.py:1888-1896`, `apps/huginn_sessiond.py:758-775` — Mail store and search connections, calendar-alert tick database.
- **What the code does:** No connection anywhere sets write-ahead logging, a busy timeout, or a synchronous mode. Mail search opens a second connection outside the main lock and returns an empty list on any database error. The session daemon sends notifications over D-Bus while its connection is still open inside the insert loop, and it pre-creates its database at mode `0o600` only when the file is absent.
- **What could go wrong:** Searching during a sync silently returns no results, which looks like an empty mailbox. One locked tick can drop that minute's reminders with no warning.
- **Fix:** Set write-ahead logging, a busy timeout of about five seconds, and normal synchronous mode on every connection. Surface lock errors to the user. Collect notifications before closing the connection, and fix permissions on existing database files as well as new ones.

### F43 — High — Data Loss and Concurrency — A failed save can lock you out of encrypted rooms for good

- **Where:** `apps/huginn_messages.py:368-385`, `apps/huginn_messages.py:417-421` — `_connect` store key, `_keep_account`.
- **What the code does:** A fresh random store key is generated and the old encrypted store is moved aside. The vault save is emitted without waiting, sync starts at once, and the account save swallows vault and disk errors.
- **What could go wrong:** If that one vault write fails, the new encrypted store is locked with a key kept nowhere. After a restart, encrypted rooms are unreadable and nothing ever warned you.
- **Fix:** Save the secret and check success before replacing the store. On failure, keep the old store and say so in plain words.

### F44 — High — Concurrency — Clipboard history races with itself

- **Where:** `apps/huginn_clipboard.py:47-111`, `apps/huginn_clipboard.py:290-303`, `apps/huginn_clipboard.py:336-401` — `_index`, `_save`, `add`, `pin`, `remove`, `clear`.
- **What the code does:** Each index write is atomic through `huginn_store`, but every operation is an unlocked read-modify-write shared by per-copy watcher processes and shell actions. Trimming deletes files from a stale snapshot. A damaged index reads as empty and is then overwritten, which orphans the pinned files. The payload permission half is F57.
- **What could go wrong:** Copying while pinning or clearing can drop a new entry, bring back a deleted one, delete its file, or discard the whole kept history after one corrupt byte.
- **Fix:** Add one lock-guarded change helper that re-reads inside the lock, copying the reminders pattern in F82. Load through `read_json` so damage is kept and reported.

There is no F45 finding. That number was an empty placeholder in the audit working papers and is skipped here so that every other number still matches those papers.

### F46 — High — Security — Contacts and calendar are repeatedly downgraded to world-readable

- **Where:** `apps/huginn_accounts.py:84`, `apps/huginn_accounts.py:96`, `apps/huginn_accounts.py:505-533`, `apps/huginn_accounts.py:643`, `apps/huginn_sync.py:544-562`, `apps/huginn_more.py:832-838` — personal files written with no explicit mode.
- **What the code does:** Calendar, contacts, account metadata, and the Mail account list are written with default permissions, typically `0644`. Sync and Contacts write the same contacts file at `0o600`, so each accounts sync downgrades its privacy again. Wider metadata cases are in F57.
- **What could go wrong:** Any other local account on the machine can read your contacts, calendar events, and account details.
- **Fix:** Pass mode `0o600` at every write of these files, in every writer, so no later sync can undo it.

---

## Medium findings (30)

### F47 — Medium — Concurrency — Changed-on-disk checks leave a gap before the write

- **Where:** `apps/huginn_office.py:283-309`, `apps/huginn_code.py:1043-1059` — `FileList._target` stamp check, `Doc.save` time check.
- **What the code does:** Both compare a stamp or modification time and write later, with no lock held between the check and the replace.
- **What could go wrong:** Another program that writes in the gap is still overwritten, instead of triggering the changed-on-disk protection you were promised.
- **Fix:** Re-check inside the write or re-stat around the replace. Keep the history copy, or take a per-file advisory lock.

### F48 — Medium — Data Loss — Frequent autosaves run on the typing thread

- **Where:** `apps/huginn_office.py:158-206`, `apps/huginn_clips.py:2718-2746`, `apps/huginn_animate.py:129-130`, `apps/huginn_app.py:3270-3273`, `apps/huginn_app.py:3434-3457`, `apps/huginn_accounts.py:892-910`, `apps/huginn_auth.py:241-248`, `apps/huginn_tempo.py:1117-1122`, `apps/huginn_tempo.py:3023-3035`, `shell/huginn_compositor.py:416-435`.
- **What the code does:** Office zips every 800 ms pause, Clips writes whole JSON per edit, Flipbook saves every four seconds, and Notes saves after 700 ms with two disk flushes, all on the interface thread. Vault re-sealing from account and authenticator actions, Tempo sound writes in interface callbacks, and a screenshot save do the same. Notes also keeps no recovery copy when saves keep failing.
- **What could go wrong:** Large files freeze the window after every pause and stutter typing on slow disks. Killing the frozen app interrupts saving itself.
- **Fix:** Snapshot the data and write on one ordered worker thread per document. Keep a `huginn_store` recovery copy when the real save fails.

### F49 — Medium — Data Loss — Exports overwrite the last good copy first

- **Where:** `apps/huginn_writer.py:2173-2186`, `apps/huginn_writer.py:2283-2320`, `apps/huginn_sheets.py:1725-1747`, `apps/huginn_sheets.py:1919-1935`, `apps/huginn_slides_model.py:854-889`, `apps/huginn_animate_export.py:94-119`, `apps/huginn_animate_export.py:200-241`, `apps/huginn_clips.py:4790-4804`, `apps/huginn_clips.py:5070-5077`, `apps/huginn_clips.py:5292-5301`, `apps/huginn_tempo.py:3202-3217`, `apps/huginn_tempo.py:3266-3274`, `apps/huginn_tempo_engine.py:2261-2269`, `apps/huginn_tempo_game.py:115-192`, `apps/huginn_tempo_game.py:3759-3761`, `apps/huginn_animate.py:2043-2059`.
- **What the code does:** Exports truncate in place through text writes, PDF writers, image saves, or `ffmpeg -y`, or they pick names with existence loops. One Flipbook safety path falls back to a predictable shared-temp name and clears the dirty flag although the real file never saved.
- **What could go wrong:** A crash leaves a half export that looks finished. Re-exporting destroys the previous good copy before the new one exists, and sprite-sheet sidecar files can end up mixed from two runs.
- **Fix:** Write to a part file beside the target, check success and size, flush, then replace. Claim new names with exclusive create. Keep recovery copies private and keep the dirty flag until the real save lands.

### F50 — Medium — Data Loss — Damaged files read as empty, then emptiness is saved back

- **Where:** `apps/huginn_alarms.py:25-38`, `apps/huginn_deskprefs.py:16-29`, `apps/huginn_deskprefs.py:44-69`, `apps/huginn_app.py:4210-4227`, `apps/huginn_look.py:287-328`, `apps/huginn_recent.py:50-71`.
- **What the code does:** Corrupt JSON for alarms, desktop preferences, and calculator history reads as empty or defaults with no preserved copy. The next change writes that emptiness back. Desktop preferences also swallow disk errors while announcing a change. The recent-files list uses a predictable per-process temp name with no flush or lock against other desktop writers.
- **What could go wrong:** One corrupt byte permanently deletes all alarms and cities, dock preferences, or calculator history. Recent entries keep only whichever writer went last.
- **Fix:** Load through `huginn_store.read_json`, which keeps the damaged file and reports it. Lock read-modify-write sequences and use a flushed unique temp file for the recent list.

### F51 — Medium — Data Loss — Many save failures are swallowed in silence

- **Where:** `apps/huginn_code.py:1874-1884`, `apps/huginn_code.py:4789-4808`, `apps/huginn_code.py:5913-5923`, `apps/huginn_easel_ui.py:385-392`, `apps/huginn_easel_ui.py:603-611`, `apps/huginn_mail.py:2458-2471`, `apps/huginn_app.py:4390-4395`, `apps/huginn_accounts.py:933-939`, `apps/huginn_accounts.py:991-997`, `apps/huginn_writer.py:253-263`, `apps/huginn_code_game.py:493-506`.
- **What the code does:** The unsaved-work stash, editor picks, outside editor settings, Easel preferences, Mail drafts, Clock changes, rotated sign-in tokens, the speller fallback, and bug-report notes all pass silently or return without telling you when the write fails. The stash also skips buffers of 4 MB and up although 8 MB can be edited.
- **What could go wrong:** On a full or failing disk, work looks saved and is gone at the next start. When a provider invalidates the old refresh token, a silent token-save failure signs you out for good.
- **Fix:** Emit the existing failure signals once per failure, as Books and Reminders already do. Retry token saves and keep the prior on-screen state when a save fails.

### F52 — Medium — Data Loss — A long tail of small state writes bypasses the safe helper

- **Where:** `apps/huginn_build.py:56-69`, `apps/huginn_ship.py:68-119`, `apps/huginn_games.py:217-221`, `apps/huginn_games.py:578-587`, `apps/huginn_games.py:651-707`, `apps/huginn_sessiond.py:921-943`, `apps/huginn_sessiond.py:1109`, `apps/huginn_sessiond.py:1350`, `apps/huginn_snapshots.py:170-181`, `apps/huginn_snapshots.py:433`, `apps/huginn_settings.py:2565-2576`, `apps/huginn_settings.py:2882`, `apps/huginn_settings.py:3048`, `apps/huginn_settings.py:3460`, `apps/huginn_clips.py:2700-2716`, `apps/huginn_tempo_edit.py:2098-2114`, `shell/huginn_shell.py:681-693`, `shell/huginn_shell.py:1827-1837`, `shell/huginn_system.py:1102-1109`, `shell/huginn_system.py:1570-1578`, `shell/huginn_search.py:209-233`, `shell/huginn_tour.py:101-115`, `shell/huginn_gametest.py:433-456`, `apps/huginn_looks.py:165-186`, `apps/huginn_looks.py:561-577`, `apps/huginn_extra.py:193-206`, `apps/huginn_extra.py:1102-1110`, `apps/huginn_more.py:2072-2096`, `compositor/src/gamemode.rs:58-73`, `compositor/src/udev.rs:2705-2717`.
- **What the code does:** Engine configuration, ship logins and release notes, a Steam wrapper and one-time Steam backups, session state, snapshot metadata, shell flags and counters, wallpaper imports, and desktop files are all written directly in place. The Phone previews privacy switch reverts to on when its file is corrupt. The Rust markers record success before the write, so failures never retry.
- **What could go wrong:** Each crash loses only a small thing, but the list is long. The worst cases pair the wrong kernel with a restored snapshot, lose the only pre-change Steam backup, or quietly turn a privacy switch back on.
- **Fix:** Route each write through `huginn_store`, with a flushed temp-and-replace for backups and unit files. Record Rust marker state only after successful writing, and import wallpapers to a fresh name.

### F53 — Medium — Security — Scratch files use fixed names or are never cleaned up

- **Where:** `apps/huginn_app.py:228-246`, `apps/huginn_app.py:5059-5247`, `apps/huginn_app.py:3596-3600`, `apps/huginn_capture.py:42`, `apps/huginn_capture.py:79`, `apps/huginn_capture.py:195-202`, `apps/huginn_machines.py:33-34`, `apps/huginn_machines.py:576-585`, `apps/huginn_ai.py:51`, `apps/huginn_ai.py:648-743`, `apps/huginn_slides.py:1077-1083`, `apps/huginn_writer.py:2246-2271`, `apps/huginn_fonts.py:323-345`, `shell/huginn_system.py:1831-1866`, `shell/huginn_tray.py:83-101`, `shell/huginn_compositor.py:394-414`.
- **What the code does:** Grabs, captures, thumbnails, and logs use fixed `/tmp` names. One cleanup deletes a folder tree before its symlink check. A pre-creatable runtime folder holds local-model token state. A predictable font-try folder feeds Qt's font parser. Temporary copies of mail photos, clipboard pictures, and print PDFs are deleted by nothing when the app quits early.
- **What could go wrong:** Other local users can plant links or names in advance, or swap bytes that a parser then reads. Private photos and documents pile up in `/tmp` until reboot.
- **Fix:** Use unique temp files inside verified private `0o700` runtime folders. Check ownership before any recursive delete or folder reuse. Write logs without following links at mode `0o600`, delete scratch on hand-off or close, and sweep leftovers at start-up.

### F54 — Medium — Data Loss — Free names are chosen, then grabbed too late

- **Where:** `apps/huginn_app.py:249-260`, `apps/huginn_app.py:3464-3470`, `apps/huginn_app.py:4170-4177`, contrast `apps/huginn_app.py:122-131`; `apps/huginn_mail.py:2095-2103`, `apps/huginn_phoned.py:895-962`, `apps/huginn_phoned.py:1246-1253`, `apps/huginn_extra.py:1128-1160`.
- **What the code does:** Free-name helpers test existence and create the file later with truncating writes. Phone receives share one part file across devices under only a per-device lock, with no flush. Podcast keeps share a predictable part name.
- **What could go wrong:** A file created in the gap is truncated without a prompt. Two phones sending the same photo name together interleave into one corrupt file that is reported as success.
- **Fix:** Reserve names with exclusive create and retry, as the Bin move already does. Give each transfer a unique part suffix under one global lock and flush before replace.

### F55 — Medium — Concurrency — Caches and work files share one fixed name

- **Where:** `apps/huginn_clips.py:3339-3349`, `apps/huginn_slides.py:210-240`, `apps/huginn_app.py:6509-6613`, `apps/huginn_tempo.py:4011-4021`, `apps/huginn_tempo_editor.py:650-669`, `apps/huginn_extra.py:1430-1527`.
- **What the code does:** Clips instances share an MLT file and a frame picture. Slides, file thumbnails, and Books write cache images straight to final names from several threads or processes, and Books then keeps a truncated cover forever because its timestamp looks fresh. A second Tempo instance truncates the crash log, and edited-region names come from time modulo 100000 with no existence check.
- **What could go wrong:** You see the wrong preview, torn thumbnails and covers, and crash blame attached to the wrong run. Region audio still referenced by undo can be replaced under it.
- **Fix:** Use per-process or random temp names and replace atomically. Validate cached images on read and keep per-process crash logs.

### F56 — Medium — Security — Vault leftovers weaken an otherwise strong core

- **Where:** `apps/huginn_vault.py:303-304`, `apps/huginn_vault.py:355-387`, `apps/huginn_vault.py:457-471`, `apps/huginn_vault.py:510-563`, `apps/huginn_vault.py:694-724`, `apps/huginn_vault.py:740-741`, `apps/huginn_pam.py:323-333`, `apps/huginn_signind.py:504-512`, `apps/huginn_app.py:7212-7225`. The core vault save itself is safe; see F79.
- **What the code does:** The vault backup is copied in place, following symlinks, with no flush and no automatic restore. The sharing preference is a plain write, and reading it fails open to sharing on after a parse error. The wrong-guess counter is an unlocked read-modify-write with a predictable `/tmp` fallback where a planted symlink silently disables back-off. Locking only rebinds an immutable bytes key, and neither the vault agent nor the app host disables core dumps for the process holding the key. The core-dump point is a new critic finding.
- **What could go wrong:** Your one vault backup can be torn, sharing can silently turn back on after a crash, and guessing back-off can be switched off. Decrypted secrets and the key can also persist in memory images, swap, or crash dumps after you lock the vault.
- **Fix:** Make the backup through the `huginn_store` pattern and restore it when unsealing fails. Store the sharing preference fail-closed at mode `0o600`. Count misses under a lock in the runtime folder only. Hold the key in a wipeable buffer and apply the same no-dump hardening that PAM already uses.

### F57 — Medium — Security — Permissions are tightened after private content is already written

- **Where:** `apps/huginn_mail.py:669-689`, `apps/huginn_mail.py:1341-1350`, `apps/huginn_mail.py:1480-1483`, `apps/huginn_mail.py:1718-1725`, `apps/huginn_more.py:549-585`, `apps/huginn_more.py:1121-1127`, `apps/huginn_more.py:1631-1689`, `apps/huginn_clipboard.py:95-104`, `apps/huginn_signind.py:657-661`, `apps/huginn_container.py:260-288`, `apps/huginn_container.py:615-640`.
- **What the code does:** The Mail database and clipboard payloads are created at default permissions and tightened afterwards. Mail account details, weather places at a deliberate `0o644`, and backup state expose providers and home locations. A legacy encoded keys file lingers until a successful unlock. Compose overrides can embed container tokens at default permissions, the sign-in frame folder is `0o755`, and the well-guarded passwords CSV export stays as plain text until you delete it.
- **What could go wrong:** Other local accounts can read mail snippets during creation windows, copied secrets if the private folder ever regresses, locations and tokens, and sign-in pictures. Old mailbox passwords persist in plain sight.
- **Fix:** Create through `huginn_store` at mode `0o600`, or pre-create databases at `0o600` inside `0o700` folders. Migrate or warn about the legacy keys file even while locked, tighten the frame hand-off, and follow up on exported password files with a timed-delete reminder.

### F58 — Medium — Data Loss — Several downloads have no size limit, or hide truncation

- **Where:** `apps/huginn_godot.py:148-169`, `apps/huginn_accounts.py:124-127`, `apps/huginn_accounts.py:656-672`, `apps/huginn_games.py:720-728`, `apps/huginn_gamemode.py:80`, `apps/huginn_feeds.py:410-428`.
- **What the code does:** Godot streams with no cap until the whole file is written and only then hashes it. Account and game API replies are read without bound. Feeds reads up to a fixed cap, silently truncates, and parses the cut body, and plain `http` feeds are also accepted.
- **What could go wrong:** A hostile or broken server fills your disk or memory before any checksum runs, kills sync, or quietly drops the newest feed items.
- **Fix:** Cap by expected size or content length, read one byte past the cap, and reject oversize replies with a plain message. That pattern already exists in the storefront fetch. Warn on `http` feeds.

### F59 — Medium — Security — Model fingerprints can vouch for themselves

- **Where:** `apps/huginn_ai.py:516-531`, `apps/huginn_ai.py:601-632`, `apps/huginn_clips.py:1037-1046`, `apps/huginn_games.py:720-797`, `apps/huginn_godot.py:222-258`, `apps/huginn_extra.py:1617-1623`.
- **What the code does:** For hosted models, the file and its hash both come from the same mutable listing, and the hash check is skipped when no large-file identifier exists, leaving size only. Speech models download on first use with no hash and no local-only flag. Godot and Proton sums are unsigned files from the same release, although those downloads are otherwise careful; see F81. Translation model verification sits entirely inside its library.
- **What could go wrong:** A taken-over repository passes its own new checksum. A same-size substituted model is handed to the local model runner, and speech quietly needs the internet despite on-this-computer wording.
- **Fix:** Pin revision and SHA-256 in source, as dictation already does. Refuse unknown hashes. Ship or require local speech models, or disclose and verify the first download.

### F60 — Medium — Security — The feed address guard still allows home-network requests

- **Where:** `apps/huginn_extra.py:45-91` — `fetch`, `reachable_host`. The guard itself is sound for schemes, loopback, and caps.
- **What the code does:** Plain `http` is allowed and private LAN addresses pass by design. The hostname is resolved for the check and resolved again by the fetch, which leaves a DNS-rebinding gap between check and use.
- **What could go wrong:** A malicious feed can still make requests to home-network devices, and `http` content can be rewritten in transit.
- **Fix:** Block private addresses for feed-supplied addresses. Connect to the validated address or re-check the peer, and prefer `https`.

### F61 — Medium — Security — AI sign-in accepts any code raced to its local callback

- **Where:** `apps/huginn_ai.py:790-825`, contrast `apps/huginn_mail.py:162-238` — `openrouter_signin`.
- **What the code does:** Any `GET` code is accepted with no state value and no path check, and success is replied unconditionally. Mail sign-in in the same codebase verifies a random state with PKCE on loopback binds; see F80.
- **What could go wrong:** A local process or website probe can race a code in first and bind Huginn AI to an attacker's account, including prompts and billing.
- **Fix:** Send a random state value and verify it with the expected path before accepting anything, as Mail sign-in does.

### F62 — Medium — Security — Remote passwords travel in visible command lines

- **Where:** `apps/huginn_sharing.py:100-143`, `apps/huginn_remote_deck.py:141-166`, `apps/huginn_code_studio.py:356-366`, `apps/huginn_ai.py:726-743`.
- **What the code does:** The remote-desktop password goes in a command-line argument visible in `/proc`, with a trust-on-first-use certificate fallback. Deck SSH and Studio git clone accept new host keys without asking. The local model-server token also appears in its command line.
- **What could go wrong:** Local users can read live remote passwords from the process list. A first-connection impersonator is silently trusted for every later transfer or clone.
- **Fix:** Pass secrets through standard input or the environment, never arguments. Show fingerprints for confirmation on first use and then pin them, as the sharing short-print pattern does.

### F63 — Medium — Security — Caller checks have gaps beside a strong core

- **Where:** `shell/huginn_compositor.py:137-156`, `shell/huginn_compositor.py:437-445`, `shell/huginn_island.py:34-44`, `shell/huginn_island.py:136-147`, `shell/huginn_island.py:318`, `compositor/src/dbus.rs:168-260`, `compositor/src/dbus.rs:291-294`, `compositor/src/dbus.rs:373-376`, `compositor/src/dbus.rs:591-595`, `compositor/src/huginn.rs:57-64`, `compositor/src/huginn.rs:313`, `compositor/src/afar.rs:53-54`, `compositor/src/rdp.rs:1151-1158`, `compositor/src/state.rs:762-777`. The main allow check itself is safe; see F87.
- **What the code does:** The Python preview compositor handles lock, blank, screenshot, and capture with no sender check. Live islands accept any caller's items and actions. In Rust, stopping a share lacks the allow check, phone-remote input is not refused while locked although RDP input is, the allow verdict is cached per bus name from a process identity with a narrow deny list, and the Wayland socket inherits whatever runtime folder and umask the environment provides.
- **What could go wrong:** Sandboxed apps that can reach the bus can screenshot, lock, or spoof islands in preview mode. Anyone can stop a share, the phone-remote path can type at the lock screen, and code injected into a genuine Huginn program can inherit its trust.
- **Fix:** Check sender user and process identity per call, give islands per-sender ownership, gate share-stop, and refuse phone-remote input while locked. Re-validate sensitive callers, widen the deny list, and verify the runtime folder is `0700` with a strict umask. Whether every shell-called Rust method is sender-checked beyond this gate is listed under "What was not checked".

### F64 — Medium — Security — Any local program can hijack the game link

- **Where:** `apps/huginn_godot_link.py:442-463`, `apps/huginn_budgets.py:297-335` — `GameLink._came`, budgets `Listener`.
- **What the code does:** Any loopback TCP connection is accepted without authentication. It takes over the game line and receives debugger, reload, and property commands.
- **What could go wrong:** Another local process can hijack the link and feed fake frame and error data, so performance budgets appear to pass when they do not.
- **Fix:** Verify the peer through `/proc` socket ownership against the launched game, using the same pattern as the language-server bridge in F82.

### F65 — Medium — Data Loss — Tool installs delete the working copy before the new one lands

- **Where:** `apps/huginn_godot.py:248-258`, `apps/huginn_games.py:749-797`, `apps/huginn_debug.py:124-169`, `apps/huginn_ship.py:396-444`.
- **What the code does:** Godot, Proton, and tool getters delete the destination tree and then rename the staging copy into place. The extension variant of this pattern is F29.
- **What could go wrong:** A crash or rename error in the window leaves no installed editor or tool where a working one was a second before.
- **Fix:** Rename the destination aside, rename staging in, delete the old copy last, and restore it on failure.

### F66 — Medium — Concurrency — Histories and recipes lose entries under concurrent writers

- **Where:** `apps/huginn_protontest.py:233-360`, `apps/huginn_ship.py:100-105`, `apps/huginn_tempo_edit.py:2098-2114`, `apps/huginn_settings.py:120-137`.
- **What the code does:** Test history, ship recipes, and KDE settings files are loaded, edited, and whole-rewritten with no lock, although single writes are often atomic. Recipe deletion uses a plain in-place write.
- **What could go wrong:** Concurrent writers each lose the other's entry or key. A crash while deleting one recipe can lose every recipe.
- **Fix:** Hold a file lock or in-process lock around each read-modify-write, or keep one file per entry. Write recipe deletion through `huginn_store`.

### F67 — Medium — Concurrency — Background workers touch state owned by the window

- **Where:** `apps/huginn_code_ai.py:264-405`, `apps/huginn_app.py:1801-1812`, `apps/huginn_app.py:5643-5744`, `apps/huginn_clips.py:2364-2444`, `apps/huginn_animate.py:420-470`, `apps/huginn_more.py:1141-1254`, `apps/huginn_accounts.py:816-874`, `apps/huginn_dictate.py:429-431`.
- **What the code does:** AI workers read live document text from background threads. Files progress and dictation mutate and emit from worker threads. Library tag scans mutate shared state across overlapping rescans with no lock. Clips play and stop can leave two loops running, lip-sync workers write fields the window then reads with the busy flag never tested, weather search replies are not checked for staleness, and account adding checks duplicates on its thread against window-side changes.
- **What could go wrong:** Torn model context, dictionary-changed-size errors, double playback, mouth shapes on the wrong layer, stale search results replacing newer ones, and resurrected or duplicated accounts.
- **Fix:** Snapshot on the interface thread and carry results back through signals to interface-thread handlers. Serialise scans, add generation counters or locks for playback, refuse lip-sync while busy, tag-check search replies, and re-check accounts on the interface thread.

### F68 — Medium — Data Loss — Two apps keep preferences in settings that are never flushed

- **Where:** `apps/huginn_animate.py:142-144`, `apps/huginn_animate.py:2091-2116`, `apps/huginn_tempo_editor.py:176-177`, `apps/huginn_tempo_editor.py:1001-1002`, `apps/huginn_tempo_editor.py:1271-1275`.
- **What the code does:** Tips, the recent list, and editor preferences are set through `QSettings` and never explicitly synced. Two instances share one settings file, last writer wins. The critic confirms these are two of only three `QSettings` uses in the whole tree, and the third in the shell is read-only.
- **What could go wrong:** A crash loses recent-list and preference updates. No user documents are at risk, which is why this stays Medium.
- **Fix:** Sync after recent-list updates, or accept the small loss window and document it where the setting is defined.

### F69 — Medium — Concurrency and Data Loss — The compositor can be frozen or poisoned through its own locks

- **Where:** `compositor/src/displays.rs:152-158`, `compositor/src/displays.rs:182-193`, `compositor/src/color.rs:772-798`, `compositor/src/rdp.rs:946-1049`, `compositor/src/look.rs:1360-1379`, `compositor/src/dbus.rs:291-294`, `compositor/src/dbus.rs:637-700`, `compositor/src/shortcuts.rs:155-195`.
- **What the code does:** Colour profiles are read whole into memory before the size check runs. Setting an ICC file loops blocking reads up to 32 MB under an unwrap-on-poison lock. Share start loads TLS material and then waits up to five seconds on the event loop after a probe-bind race that reports success before the real bind. Glass and judge locks use unwrap across bus and render threads. Shortcut reload does file reading and parsing on the bus thread without authentication, and a thread-spawn failure aborts the session.
- **What could go wrong:** Any app or user file choice can freeze or exhaust the memory of the whole desktop. Sharing can falsely report that it started, and one panic can poison rendering into a session end.
- **Fix:** Stat and cap reads before loading, and do large reads off the event loop. Bind sharing once and report ready only after listening. Use poison-tolerant locks, move shortcut reload onto the request pattern, and degrade gracefully when a thread cannot start. As with F39, this is code reading only and any fix makes `prebuilt/` stale until rebuilt.

### F70 — Medium — Security and Data Loss — Installer keys and logs outlive their welcome

- **Where:** `apps/huginn_install_engine.py:609-618`, `apps/huginn_install_engine.py:771-778`, `apps/huginn_install_engine.py:1222-1225`, `apps/huginn_install_engine.py:127-132`, `apps/huginn_install_engine.py:1352-1358`, `apps/huginn_installer.py:1466-1473`, `apps/huginn_first_start.py:309-318`.
- **What the code does:** The disk-encryption recovery key can fall back off memory-backed storage and is only unlinked, not overwritten. Log redaction misses recovery-key and TPM-PIN fields and logs are created at default permissions. First-start task and status files are written and only then tightened, non-atomically. Fresh-install system writes finished with a sync at unmount were judged lower stakes and are not part of this finding.
- **What could go wrong:** Recovery keys can persist in free disk blocks or in unredacted world-readable logs. Torn first-start files silently skip steps and briefly leak owner and Windows details.
- **Fix:** Require memory-backed storage for the key and overwrite before unlinking. Extend log redaction, create logs at mode `0o600`, and write task and status files through `huginn_store` at mode `0o600`.

### F71 — Medium — Data Loss — Disabling an autostart entry can leave it enabled

- **Where:** `apps/huginn_autostart.py:130-159`. The atomic tail at lines 157 to 158 is safe. New finding by the critic.
- **What the code does:** Disabling a system entry first copies it onto the final user name, and only afterwards rewrites it atomically with the hidden flag set.
- **What could go wrong:** A crash or full disk between the two steps leaves a torn user copy shadowing the system entry without the hidden flag. The program you disabled starts anyway at next sign-in.
- **Fix:** Write the edited text in one `huginn_store` atomic write instead of copy-then-rewrite.

### F72 — Medium — Security — Perforce output is parsed with an unsafe loader

- **Where:** `apps/huginn_vcs.py:280-302` — `parse_marshal`. This is the sole `marshal.load` in the tree, confirmed by the critic.
- **What the code does:** Marshal loading builds arbitrary objects from server-supplied bytes before the dictionary check runs. Opening a folder can trigger it through the Files version-control look-up.
- **What could go wrong:** A hostile Perforce server feeds the unsafe parser directly. A reliable crash is the minimum outcome, and marshal is explicitly not safe for untrusted data.
- **Fix:** Parse the text tagged output instead. If marshal must stay, unmarshal in a resource-limited throwaway subprocess.

### F73 — Medium — Data Loss — Notebooks, scene merges, and one log quietly lose content

- **Where:** `apps/huginn_notebook.py:82-91`, `apps/huginn_notebook.py:135-154`, `apps/huginn_code_game.py:642-666`, `apps/huginn_capture.py:27-34`.
- **What the code does:** Cells over the output limit silently drop their earliest outputs, and saving then writes the reduced notebook as the file. Scene settle writes the merged scene without rechecking whether it changed since the sides were read, although the git index sides remain until resolved. The screenshot log appends without any cap on every failure.
- **What could go wrong:** Saved notebooks no longer show what long runs produced. A Godot edit made while you choose merge sides is overwritten, and a persistently failing grab grows its log without bound.
- **Fix:** Insert an explicit omitted-output marker so the loss is visible. Refuse to settle when the file has moved, and cap or rotate the log as the crash folder does.

### F74 — Medium — Security — The polkit prompt allows unlimited rapid guessing

- **Where:** `apps/huginn_polkit.py:204-230`, `apps/huginn_polkit.py:272-281`, `apps/huginn_polkit.py:323`. The sender check itself is safe; see F79.
- **What the code does:** Every failed password immediately starts a fresh session with no agent-side delay or cap. Throttling is left entirely to PAM and faillock configuration.
- **What could go wrong:** On a system without faillock, anyone at the desktop prompt can guess passwords as fast as they can type or script.
- **Fix:** Add an agent-side growing delay and cap, mirroring the miss counting that PAM sign-in already does.

### F75 — Medium — Data Loss — The shell waits on the compositor and re-reads all history every time

- **Where:** `shell/huginn_system.py:628-629`, `shell/huginn_system.py:709-710`, `shell/huginn_system.py:766`, `shell/huginn_system.py:1041-1109`, `shell/huginn_system.py:1182-1196`, `shell/huginn_system.py:1389-1416`, `shell/huginn_system.py:1486-1496`, `shell/huginn_system.py:1716-1763`, `shell/huginn_system.py:1878-1899`, `shell/huginn_hwstats.py:99-115`.
- **What the code does:** Synchronous D-Bus calls with one to two second timeouts stack up per window action on the shell interface thread. The whole notifications history file is read and parsed on every Control Centre open just to keep 60 lines. Busy flags are cleared from worker threads without ordering, whose worst case is duplicate work.
- **What could go wrong:** A busy or hung compositor freezes the dock and top bar for seconds per click. Opening history gets slower forever as the file grows.
- **Fix:** Cache name ownership from change signals, use fire-and-forget calls where no reply is used, and read history from the tail incrementally. Clear busy flags in interface-thread signal handlers.

### F76 — Medium — Security — A shared helper swaps process-wide permissions while threads run

- **Where:** `apps/huginn_helpers.py:59-83`, `apps/huginn_privacy.py:152-168`, `apps/huginn_signind.py:646`, `apps/huginn_signind.py:1184`, `apps/huginn_vault.py:558`.
- **What the code does:** The helpers process runs five job threads while one privacy path swaps the whole-process umask around file creation. The sign-in and vault uses happen in dedicated single-purpose processes around a socket bind and were judged safe.
- **What could go wrong:** Any sibling thread that creates files inside the window silently gets masked permissions. A second swapper can restore the wrong value for everyone.
- **Fix:** Drop the swap in the threaded helper. Rely on the explicit mode that `huginn_store` already applies inside the existing lock.

---

## What is already safe (12 patterns to copy)

These were verified by reading the code. They matter because most fixes above do not need a new design. They need more callers to use what already exists.

### F77 — Safe — The shared atomic save is correct

- **Where:** `apps/huginn_store.py:26-47`, `apps/huginn_store.py:61-125` — `write_bytes`, `write_text`, `write_json`, `read_json`. Confirmed identically by five audit areas.
- **What the code does:** It creates a unique temp file beside the target, sets permissions before writing (default `0o600`), flushes and flushes to disk, replaces atomically, and flushes the folder. On failure the temp file is removed and the old file is untouched. Reading a damaged JSON file moves it aside as damaged and raises, instead of pretending it was empty.
- **What could go wrong:** Nothing on this path. A crash leaves the whole old file or the whole new file.
- **Fix:** Keep it and route the bypasses in F19 to F23, F37, and F49 to F52 through it.

### F78 — Safe — Native document saves, the unsaved-work stash, and version history

- **Where:** `apps/huginn_writer.py:757-790`, `apps/huginn_sheets.py:1682-1706`, `apps/huginn_slides.py:409-426`, `apps/huginn_office.py:283-309`, `apps/huginn_app.py:3270-3273`, `apps/huginn_app.py:3442-3457`, `apps/huginn_app.py:4118-4162`, `apps/huginn_code.py:1043-1067`, `apps/huginn_code.py:4789-4849`, `apps/huginn_code.py:5549-5588`, `apps/huginn_code.py:8018-8054`, `apps/huginn_code_more.py:769-795`, `apps/huginn_build.py:714-768`, `apps/huginn_tempo.py:521-532`, `apps/huginn_animate.py:2143-2224`, `apps/huginn_clips.py:2735-2746`.
- **What the code does:** Native Office, Notes, Documents, Forge, Tempo, Flipbook, and Clips saves go through `huginn_store`. Multi-sheet CSV is diverted instead of truncated, and failures keep the dirty state so work stays visibly unsaved. Office and Forge check for external changes. Forge stashes unsaved work privately, keeps 60 versions for 30 days, remembers trusted commands by hash, and single-instances itself.
- **What could go wrong:** Nothing on these paths. The leftovers are the separate gaps in F25, F27, F47, F48, and F51.
- **Fix:** Keep this as the house pattern for every new save path.

### F79 — Safe — Vault, sign-in, and secret handling at the core

- **Where:** `apps/huginn_vault.py:73-75`, `apps/huginn_vault.py:355-387`, `apps/huginn_accounts.py:9-10`, `apps/huginn_accounts.py:82-96`, `apps/huginn_pam.py:103-297`, `apps/huginn_pam.py:323-333`, `apps/huginn_polkit.py:204-230`, `apps/huginn_sync.py:108-138`, `apps/huginn_sync.py:332-341`, `apps/huginn_signind.py:194`, `apps/huginn_signind.py:419`, `apps/huginn_signind.py:637-686`, `apps/huginn_pinentry.py:90-95`, `apps/huginn_caller.py:16-47`, `apps/huginn_pk.py:40-42`, `apps/huginn_pk.py:99-102`, `apps/huginn_sessiond.py:1534-1564`, `apps/huginn_auth.py:3-5`, `apps/huginn_auth.py:241-248`, `apps/huginn_auth.py:344-397`.
- **What the code does:** The vault uses authenticated encryption with a memory-hard key derivation, saved at `0o600` under a lock with a three-way merge. Secrets never appear in the accounts file. PAM wipes password buffers, disables dumps, and takes passwords on standard input only. Polkit checks the sender's owner. Sync sealing uses proper key derivation with authenticated data, the sign-in socket checks peer credentials, and one-time codes live only in the vault with a timed clipboard wipe.
- **What could go wrong:** Nothing on these paths. The residuals are F15 and F56.
- **Fix:** Keep it. Extend the PAM wiping and no-dump hardening to the vault agent as F56 asks.

### F80 — Safe — Mail and account transport security, including the two manual certificate checks

- **Where:** `apps/huginn_mail.py:162-267`, `apps/huginn_mail.py:732-776`, `apps/huginn_mail.py:1047-1051`, `apps/huginn_mail.py:1327-1359`, `apps/huginn_messages.py:222-241`, `apps/huginn_messages.py:369-371`, `apps/huginn_messages.py:845-870`, `apps/huginn_accounts.py:111-138`, `apps/huginn_accounts.py:652-672`, `apps/huginn_phoned.py:204-246`, `apps/huginn_phoned.py:444-449`, `apps/huginn_phoned.py:936-963`, `apps/huginn_sharing.py:104-143`.
- **What the code does:** Default verified TLS is used everywhere, encrypted upgrade is required before credentials, and sign-in uses PKCE with state on loopback binds. Tokens live only in the vault. The two places that disable automatic certificate verification do so only to fetch a fingerprint or peer certificate that is then compared byte for byte with the paired pin before anything is sent.
- **What could go wrong:** Nothing here. This is verification done by hand, not verification switched off. The residuals are F11, F16, F61, and F62.
- **Fix:** Keep this as the reference pattern for any new transport.

### F81 — Safe — Fingerprint-checked and allow-listed downloads

- **Where:** `apps/huginn_godot.py:131-258`, `apps/huginn_games.py:749-797`, `apps/huginn_gamemode.py:77-130`, `apps/huginn_dictate.py:43-48`, `apps/huginn_dictate.py:137-171`, `apps/huginn_first_start.py:26`, `apps/huginn_first_start.py:75-84`, `apps/huginn_extensions.py:106-169`, `apps/huginn_extensions.py:266-343`, `apps/huginn_features.py:52-203`, `apps/huginn_storefront.py:112-120`, `apps/huginn_app.py:5960-5976`, `apps/huginn_osupdate.py:88-101`, `apps/huginn_updates.py:80-88`.
- **What the code does:** Godot and Proton downloads are hash-checked with size caps, one deck tool is checked against a pinned hash prefix, dictation and FFmpeg hashes are pinned in source, extension downloads re-check hosts across redirects, container features verify digests, and store installs lean on signed system package paths. Update fetches are size-capped by reading one byte past the limit.
- **What could go wrong:** Nothing beyond the residuals in F58, F59, and F65. Hashes that travel with the same release prove integrity, not independent origin, and the report says so where it matters.
- **Fix:** Keep it. This is exactly the pattern that F02 to F04 and F13 lack.

### F82 — Safe — Locked stores, queued work, and snapshot discipline

- **Where:** `apps/huginn_alarms.py:41-52`, `apps/huginn_reminders.py:46-58`, `apps/huginn_reminders.py:257-273`, `apps/huginn_ai.py:680-690`, `apps/huginn_mail.py:669-721`, `apps/huginn_mail.py:1127-1173`, `apps/huginn_lazy.py:14-28`, `shell/huginn_search.py:132-173`, `shell/huginn_search.py:289-292`, `apps/huginn_animate.py:2238-2262`, `apps/huginn_tempo.py:3728-3730`, `apps/huginn_easel_ui.py:3008-3021`, `apps/huginn_lsp_tcp.py:57-120`.
- **What the code does:** Alarms, reminders, and the AI server do cross-process locked read-modify-write with tombstones for deletions. Mail serialises per account with a lock and parameterised queries. Search swaps its index under a lock and drops stale results. Exports snapshot or deep-copy and discard stale completions, and self-started language bridges prove listener ownership through `/proc`.
- **What could go wrong:** Nothing on these paths. The risk lives in the unlocked neighbours in F17, F42, F44, F66, and F67.
- **Fix:** Keep it and copy it to those neighbours.

### F83 — Safe — Hostile files are handled defensively

- **Where:** `apps/huginn_ooxml.py:32-112`, `apps/huginn_app.py:5469-5555`, `apps/huginn_osupdate.py:237-255`, `apps/huginn_clips.py:3984-3995`, `compositor/src/capture.rs:379-399`.
- **What the code does:** Office zip reading refuses encrypted, flooding, bomb, and external-entity parts without extracting. Archive extraction checks space, escapes, expansion, and symlinks into a fresh folder removed on error. Update unpacking skips traversal and non-regular members with size caps and forced modes. Clips confines project paths, and Rust capture validates shared-memory geometry with checked arithmetic.
- **What could go wrong:** Nothing found on these paths.
- **Fix:** Keep it, and route any new archive or document reader through the same checks.

### F84 — Safe — Clipboard filtering, report scrubbing, and crash-core handling

- **Where:** `apps/huginn_clipboard.py:57-61`, `apps/huginn_clipboard.py:336-391`, `shell/qml/ClipPanel.qml:5`, `shell/qml/ClipPanel.qml:58`, `shell/huginn_shell.py:1954-1960`, `apps/huginn_report.py:58-110`, `apps/huginn_report.py:226-243`, `apps/huginn_crash.py:357-383`, `apps/huginn_dictate.py:348-358`.
- **What the code does:** Clipboard history is off by default and skips password-manager content, sensitive states, and secret-shaped tokens inside a private folder. The report builder scrubs keys, tokens, and identifiers from every file, and the critic found no secret values in prints or logs. Other programs' cores go to a random runtime folder, are inspected without frame arguments, and are removed afterwards. Dictation audio stays in an auto-deleted temp folder.
- **What could go wrong:** Nothing on these paths. The index and payload residuals are F44 and F57. Scrubbing password-style command-line arguments from reports is worth adding alongside F62.
- **Fix:** Keep it.

### F85 — Safe — Recovery copies and staged restores

- **Where:** `apps/huginn_clips.py:2700-2716`, `apps/huginn_clips.py:4207-4225`, `apps/huginn_clips.py:5132-5205`, `apps/huginn_easel_ui.py:781-799`, `apps/huginn_tempo_editor.py:497-535`, `apps/huginn_snapshots.py:231-255`, `apps/huginn_app.py:1750-1877`, `apps/huginn_office.py:23-27`, `apps/huginn_office.py:103-202`, `apps/huginn_sendmail.py:12-20`.
- **What the code does:** Clips keeps 20 timestamped backups and restores as new. Easel writes recovery copies every 90 seconds. The Tempo editor stages its close backup whole in a private folder before saving. Snapshot undo copies first with rename rollback and power-cut repair. Files keeps a transfer journal that restores replaced originals, and demo and converter profiles are cleaned up reliably.
- **What could go wrong:** Nothing on these paths. The copy, flush, and threading residuals are F23, F24, F31, and F52.
- **Fix:** Keep it. F26 should copy the Easel and Clips recovery idea into the recording editor.

### F86 — Safe — Media writes that replace only whole results

- **Where:** `apps/huginn_tempo_engine.py:2221-2241`, `apps/huginn_tempo_edit.py:357-405`, `apps/huginn_tempo_edit.py:2178-2200`, `apps/huginn_animate_export.py:153-183`, `apps/huginn_animate_export.py:252-266`, `apps/huginn_photoedit.py:253-296`, `apps/huginn_extra.py:1117-1160`, `apps/huginn_easel.py:3235-3284`.
- **What the code does:** Sound, clip, video, vector, photo, and podcast writes go to part or random temp names, are deleted on failure, and replace only whole non-empty results. PSD saving goes fully through `huginn_store`, and editor saves run as background jobs.
- **What could go wrong:** Nothing apart from the missing flush noted in F23 and F49. Existing files are never half-overwritten on these paths.
- **Fix:** Add the flush before replace and keep everything else.

### F87 — Safe — Sign-in, lock screen, and the compositor trust core

- **Where:** `shell/huginn_shell.py:1499-1507`, `shell/huginn_shell.py:1870-1877`, `shell/huginn_locker.py:130-159`, `shell/huginn_compositor.py:255-310`, `shell/huginn_greeter.py:171-351`, `shell/qml/GreeterView.qml:69-166`, `shell/qml/Widgets.qml:28-51`, `shell/huginn_system.py:730-740`, `shell/huginn_system.py:1319-1322`, `shell/huginn_system.py:1716-1743`, `apps/huginn_signin_widgets.py:334-348`, `compositor/src/dbus.rs:128-260`, `compositor/src/huginn.rs:66-77`, `compositor/src/huginn.rs:192-200`, `compositor/src/huginn.rs:1134-1160`, `compositor/src/trust.rs:28-56`, `compositor/src/rdp.rs:165-169`, `compositor/src/rdp.rs:478-538`, `compositor/src/rdp.rs:928-1021`, `compositor/src/guard.rs:80-113`, `compositor/src/frames.rs:22-179`, `compositor/src/shortcuts.rs:184-195`.
- **What the code does:** Passwords stay in memory or on the peer-checked socket with miss limiting and are never written or logged. QML persists only through the atomic settings setter. The Rust bus thread only forwards requests to the event loop, sensitive methods require a genuine Huginn process identity, and no bus caller chooses a written path. The locker is spawned with a fixed path and cleared environment, privileged globals exclude sandboxed clients, remote desktop requires TLS with throttling and memory-only passwords, and panics are caught per client.
- **What could go wrong:** Nothing on these paths. The exceptions are F33, F37, F40, F63, F69, and F75.
- **Fix:** Keep new bus methods on the same request pattern so state is never touched from the bus thread.

### F88 — Safe — Surfaces that write nothing or fetch nothing, and safe parsing defaults

- **Where:** `apps/huginn_money.py:1-6`, `apps/huginn_scan.py:199-282`, `apps/huginn_lens.py:128`, `apps/huginn_menu.py:323-334`, plus `apps/huginn_picker.py`, `apps/huginn_live.py`, `apps/huginn_lazy.py`, `apps/huginn_helpers.py`, `apps/huginn_storage.py` (no persistence writes), `apps/huginn_sheet_engine.py`, `apps/huginn_sheet_checks.py`, `apps/huginn_sheet_rules.py`, `apps/huginn_easel_more.py`, `apps/huginn_animate_doc.py`, `apps/huginn_animate_fill.py`, `apps/huginn_animate_starters.py`, `apps/huginn_review.py` (no writes found), `apps/huginn_animate_lipsync.py` (read only), `apps/huginn_container.py:291-302`, `apps/huginn_messages.py:372-382`, `apps/huginn_packages.py:44-62`, `apps/huginn_first_start.py:177-185`, `apps/huginn_autostart.py:133`, `apps/huginn_autostart.py:157-158`, `apps/huginn_autostart.py:212-237`, `apps/huginn_more.py:1132-1148`, `apps/huginn_more.py:1227-1234`, `shell/huginn_search.py:320-330`.
- **What the code does:** Money, Scan, and Look Up have no network paths of their own and several shared modules persist nothing. The only YAML load is the safe loader, there is no pickle, no `QSaveFile`, and no shell-string execution in the tree, all critic-verified. Package names are validated and passed as argument lists, a browser database import is read-only, autostart commands run without a shell, weather sends only chosen coordinates to capped HTTPS endpoints from a worker, and the shell itself contains no network client code.
- **What could go wrong:** Nothing on these paths. The weather reply-ordering residual is F67 and the sole marshal loader is F72.
- **Fix:** Keep it. New features in these areas should preserve the no-write or no-network property unless there is a clear reason not to.

---

## What was not checked

An item here means unknown, not safe. Each one needs its own focused read or run before anyone claims coverage.

- Whether the Photos edit save runs on the interface thread depends on its callers in `apps/huginn_app.py` (around lines 3665 and 3841), which sat outside the Office reading area and were not read. No interface-blocking claim is made for Photos.
- Helper bodies outside the Office area were not audited: the IAMF maker used by Clips and Tempo exports, the sign-in publish helper used by Tempo, and the QML pages invoking these actions. Three Tempo audio call sites (`apps/huginn_tempo.py:1651`, `1734`, `1814`) were judged through the shared sound writer and representative callers, not read one by one. The recent-files helper itself was audited as F50.
- Forge delegates not inspected include the bug-capture folder zipper, devcontainer fetching behind container start (the fetch itself is F81), package install behind the pack installer (its name validation is F88), and Perforce and Git LFS claim logic reached from save. Direct writes from `apps/qml/Code.qml` were not checked, and four Forge-adjacent modules (Emmet, TextMate, code tests, Godot scene) were search-covered but not read line by line.
- Release apt-side and streamer bodies were not read line by line, so apt signature behaviour is inferred from configuration and defaults. Greeter frame picture modes on the compositor side were not seen. AccountsService system writes are upstream code. The portal module past line 261 was search-covered only.
- Store delegate writes beyond the audited fetch and remote-add paths, and Terminal shell-history files written by your own shell, were not inspected.
- QML remote loading was not inspected, including image and loader fetches for store icons, artwork, and map tiles, because they do not appear in Python searches. Library-internal network behaviour for Matrix and translation downloads was not inspected beyond call sites. Phone pairing approval from line 972 onward was not read in full, so first-pair trust is unverified. One debug socket call and the full Store class body were only spot-read. The browser's own networking lives in a separate repository, and PackageKit and Flatpak signature verification inside those systems was not audited line by line.
- Shell delegates not audited include notification-history append atomicity, permissions, and rotation in the session daemon (the shell only reads it), the look-apply subprocess, capture and screencast engine internals beyond the cited lines, sign-in widget sources, clipboard watcher process management, and shell search AI beyond F11, F59, and F61.
- On the server side, the Rust allow gate was read, but whether every individual compositor method the shell calls is sender-checked in Rust was not exhaustively verified. The Python preview compositor gap in F63 stands on its own either way.
- All compositor verdicts are code reading only. It cannot be built or run outside `scripts/build.sh`, and no compiler lint or unit test was run by any auditor. The actual Wayland socket mode lives inside the vendored Smithay listener and the X11 socket belongs to external XWayland. Screen-sharing certificate permissions and one-time password generation live in the calling Python app. Whether Python settings or shell code also write the compositor's three JSON files directly was not judged.
- Not all roughly 190 thread sites were opened line by line. Read-only fetch threads in Forge, Tempo, Settings, and the app host were sampled. Whether opening an untrusted notebook auto-runs cells was not verified. Temporary-folder severities assume multi-user installs matter, and QML-side workers were out of scope.
- No finding in this report was reproduced by running code, on hardware, or in a virtual machine. The critic's added coverage was static reading like the rest.

## Suggested order of work

1. **Stop remote code from running unverified:** F01, F07, F08, F02, F03, F04, F13, F59.
2. **Confine helpers that can write or connect:** F05, F06, F14, F64, F72.
3. **Protect the only copies:** F31, F21, F22, F09, F10, F23, F27, F19, F20.
4. **Lock the shared files:** F17, F18, F44, F42, F34, F66.
5. **Close the privacy downgrades:** F46, F15, F11, F12, F16, F33, F56, F57.
6. **Then sweep the long tail by helper adoption:** F37, F39, F50, F51, F52, followed by the remaining Medium findings in app-sized batches that respect the ownership map in `AGENTS.md`.

Each fix batch should land with the completion gate for its area from `AGENTS.md` section 8: the app smoke test for app work, the full smoke test for shared or shell work, and compiler checks plus the stated build limitation for compositor work. Nothing in this report, on its own, shows that any fix works. That still has to be tested when the fix is made.









