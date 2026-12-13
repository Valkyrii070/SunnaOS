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





