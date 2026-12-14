# Sunna OS in detail

Everything about how Sunna OS is made (called Huginn OS in earlier entries below) and what was tested, section by section, as the work went. The
[README](../README.md) is the short version.

## The build kit (Phase 1)

ISO build for Huginn OS on Ubuntu 26.04 LTS ("resolute"), pinned so the same commit builds the same image (see Reproducibility).

## Quick start (Ubuntu 24.04 or 26.04 host, ~25 GB free)

    sudo scripts/00-host-setup.sh        # once
    sudo scripts/build.sh --check        # bootstrap + verify every package name resolves
    sudo scripts/build.sh                # full build -> out/huginn-os-0.1-<date>-amd64.iso
    scripts/test-qemu.sh                 # boot it (UEFI); add --bios for legacy boot

The browser (Huginn, github.com/Valkyrii070/Huginn) is fetched into `vendor/huginn` the first time; to build with a
particular version of it, run `scripts/update-huginn.sh /path/to/Huginn` first.

Faster iterations:

    sudo scripts/build.sh --from rootfs  # skip debootstrap, reinstall packages
    sudo scripts/build.sh --from image   # only repack squashfs + ISO
    sudo scripts/build.sh --from customise   # reuse the installed chroot: overlay, apps and hooks again, then repack
    SQUASHFS_COMP=lz4 in config/build.conf for quick dev images

This is Huginn OS's own repository. Until 2026-11-19 the kit was the `os/` folder of the Huginn browser's repository
(Valkyrii070/Huginn); its history came along. The browser itself stays there, and the image fetches it from there.
Every change is checked by GitHub Actions (`.github/workflows/huginn-os.yml`: flake8 and shell syntax, and
`scripts/ci-smoke.py`, which opens every app and the shell headless; the package lists against Ubuntu 26.04 by hand).
Huginn's own compositor (`compositor/`, Rust) is built inside the image: the build puts Rust and the headers in only
while it builds, then takes them out. Its crates are fetched with `cargo` on the build computer when it has one (kept
in the work folder), otherwise inside the image.

Local settings that stay out of the repository go in `config/build.local.conf` (sourced after `build.conf`): a nearer
mirror, `SNAPSHOT=""` for the live archive, faster compression, or `APT_PROXY` / `APT_CA` for a machine that only
reaches the archive through an HTTPS proxy (used during the build only; removed before the image is packed).

## Layout

    config/build.conf            suite, snapshot date, names, compression
    config/package-lists/*.list  one package per line, # comments
    config/overlay/              copied onto the root filesystem as-is
    config/hooks/*.sh            optional scripts run inside the chroot, in name order
    apps/                        the apps: one Python host + QML per app, the shared kit, the portal backends
    shell/                       Huginn Shell: Python host + QML (top bar, dock, launcher, control centre, widgets)
    tokens/tokens.json           design tokens (single source of truth, shared with Huginn)
    tokens/gen_theme.py          tokens -> KDE colour schemes, GTK colours, Huginn's Qt colours, QML singleton
    qt/                          Huginn's own Qt look: a platform theme (menus in the top bar too) and a widget style
    scripts/                     host setup, build, QEMU test, CI smoke test, xwayland-satellite
    patches/                     small patches to software built from source (xwayland-satellite)
    mockups/                     design previews rendered from the tokens

## Try the shell without building an ISO

On any machine with Python 3:

    pip install PySide6
    python3 shell/huginn_shell.py --preview            # add --light, --realm bifrost, --open cc

The dock buttons, control centre, realm picker, dark toggle and launcher search all work in the preview.

## The apps

Twenty apps share the shell's theme, settings and component kit (`apps/qml`). Run any of them on any machine with PySide6:

    python3 apps/huginn_app.py files            # also: calendar, mail, settings, monitor, store, video, music,
                                                # notes, photos, documents, calculator, clock, terminal, screenshot, archives, welcome
    python3 apps/huginn_app.py music --demo     # --demo shows sample content; apps with files of their own (Notes, Photos, Documents, the office apps) use a folder of their own in /tmp

| App | Works now | Not yet |
| --- | --- | --- |
| Files | Browse, back/forward/up, breadcrumbs, grid and list (only the rows in view are drawn, so big folders stay quick), thumbnails for pictures, videos and PDFs (cached); tabs (Ctrl+T, Ctrl+W, Ctrl+Tab, middle-click a folder); search this folder as you type, Enter to search its subfolders, and "Inside files" to read inside text files, PDFs and office files too; select several (Ctrl/Shift click, drag a rectangle, arrows, Ctrl+A, type a name); rename one, or several at once with a shared name and numbers; quick look with Space (pictures, videos, PDFs, text), arrows to move on; cut, copy, paste, duplicate, and drag and drop (onto folders, places, drives, the Trash, and to and from other apps) with a choice when a name is taken, off the window's thread with progress and Stop; undo for the last rename, move, copy, new folder or move to Trash (Ctrl+Z), and redo (Ctrl+Shift+Z); sort by name, date, size or kind; Trash view with Put Back, Delete for Good and Empty; drives you plug in (open, eject), locked ones with their password; network places (smb, sftp, ftp, dav, nfs) with sign-in, remembered addresses and a list of computers that announce themselves on the network; Open With, with "always"; Compress to .zip; New Text File; Go to a Folder (Ctrl+L) with pinned folders; Open in Terminal; Details, with who else may open or change a thing, Locked, and Run as a program; refreshes by itself when another app changes the folder | Listing a Windows PC's shared folders (you type the folder name after its address), applying sharing to everything inside a folder, changing the owner, a pane to play video or sound in quick look. Dragging the file area no longer moves the window (it selects); the top strip still does |
| Calendar | Month view, pick a day, add and remove events (saved locally), coming-up list | Week view, repeating events, online calendars |
| Mail | Real accounts over IMAP and SMTP, always in TLS with the certificate checked; sign-in that knows the common providers, with Google and Microsoft accounts signed in on the provider's own page (OAuth 2 with PKCE, see "Mail sign-in" below) and app passwords for iCloud, Yahoo, AOL, Fastmail; every account's sign-in kept in the Passwords vault under the master password, never in a file of Mail's own; mailboxes with their roles worked out; newest 400 per mailbox with previews; read, star, unread, archive, junk, Trash, delete for good; search; write, reply, reply all, forward with quoting and threading headers; attachments both ways; address suggestions from Contacts and past mail; several accounts; an unsent message survives closing; opens email links; a local cache so it opens at once and reads offline. HTML mail is shown as text and nothing in a message is ever fetched, so trackers never load | Google and Microsoft sign-in until this copy of Huginn is registered with each (a free, one-time step only the distributor can do; see below). Tuta (it offers no IMAP); Proton only through its Bridge. Exchange without IMAP. HTML shown as designed, server-side drafts, push (it checks every 3 minutes), rules |
| Settings | Light/dark, realm, top-bar menu style, About | Network, Displays, Sound, Notifications, Apps, Users pages |
| System Monitor | Ring gauges and two-minute graphs for processor, memory and swap, network and disk; sortable process list with per-program processor, memory and disk use; right-click to end, pause, resume, force stop, show location or see properties | Network use per program (Linux does not expose it without extra tooling), start-up apps |
| App Store | A sidebar of places; Today (the kit of the week, the App of the Week, Flathub's trending and new lists); Kits that start from Huginn's own apps; Your Apps with updates; search, and an app page with facts at a glance and a picture gallery (developer screenshots, loaded from Flathub when you open the page); Get / Open / Remove through Flatpak with live progress, Verified marks from Flathub. Installed list also shows web apps installed from Huginn (any .desktop file with `X-Huginn-WebApp=true`), with Open and a confirmed Remove | Updates page. Flathub has no ratings, so none are shown. The catalogue reader is tested on a hand-made file in Flathub's format, not on the real catalogue; installing through Flatpak is untested |
| Media Player | Library from Videos, play/pause, seek, volume, full screen | Subtitles, playlists. Playback itself is untested (see below) |
| Music | Library from Music, albums, search, queue through the list, seek, volume | Tags from files, artwork, playlists. Playback itself is untested |

| Notes | Notes as Markdown or text files in Documents/Notes; saves as you type (safely, via a temporary file); search; move to trash | Formatting buttons, Markdown preview, sync |
| Photos | Grid from Pictures, by month; viewer with zoom, next/previous, details; rotate and save; move to trash | Crop and other edits, albums |
| Documents | PDF reading with page thumbnails, find, zoom, fit width. Plain-text and code editing: line numbers, colouring for common languages, find, auto-indent, word wrap; saves safely and keeps the file's encoding and line endings; warns before overwriting a file something else changed | Password-protected PDFs, annotations, printing, find and replace, several files open at once. First page fit is rough |
| Calculator | Exact decimal sums with brackets and %, live preview, keyboard entry, history | Scientific functions, unit conversion |
| Clock | World clock, stopwatch with laps, timer | Alarms and sound: they need a background service, so the timer only runs while Clock is open |
| Terminal | Your shell with colours, scrollback, resize, paste, Copy All (screen logic from the `pyte` library) | Selecting text with the mouse, tabs, profiles. Redraw is slower than a native terminal |
| Screenshot | Whole screen, or let the desktop ask for a window or area; delay; pen, box and highlighter in six colours; undo; save, copy | Crop, text labels. Capturing on Wayland (through the desktop portal), saving and copying are untested |
| Archives | Look inside zip and tar files, unpack all or one item into a new folder; refuses entries that try to write outside it | Creating archives, 7z and rar, passwords |
| Welcome | Five-step tour with a live realm and light/dark choice; shows itself once at first login | |
| Passwords | The same vault the Huginn browser fills from and saves to (one file, one master password): a login saved in the browser appears here and the other way round, with both open at once. Unlock once: unlocking either app, or Mail, unlocks the others until Lock is pressed in any of them or an hour passes unused (a switch in Passwords turns this off). Holds Mail's sign-ins too. AES-256-GCM, key from the master password by scrypt; the master password is never stored. Entries with name, password, website, notes; random passwords and word passphrases; strength meter; weak and reused flags; copy with the clipboard wiped after 30 seconds; locks itself after 5 idle minutes; slows down repeated wrong tries; import and export browser .csv; change master password; a spare of the last file | Passkeys, syncing between computers, fingerprint unlock, attachments |
| Contacts | An ordinary .vcf file any phone or app can read; alphabet index, favourites, search; names, numbers, emails, address, birthday (with "in 3 days"), website, notes; import (skips people already here) and export; fields Huginn has no box for (photos, nicknames) are carried through untouched; opens .vcf files; feeds Mail's address suggestions | Photos shown, groups, syncing with a phone or CardDAV, more than two numbers or emails editable (extra ones are kept) |
| Weather | Places you pick by name; now, 24 hours, 8 days; °F/°C; the last forecast stays readable offline. Nothing works out where you are: only the chosen place's coordinates are sent, to open-meteo.com (no account, no key; free for non-commercial use) | Radar and maps, alerts, a shell widget |
| Backup | Dated copies of Home on another drive or server; unchanged files are shared between copies (hard links), so each backup looks complete but only changes take room; daily or weekly by a systemd user timer; browse any backup and bring files back, never over what you have now; keeps the newest 30; checks free room first; stopping leaves nothing half-done | Encrypting the backup, choosing folders to leave out, restoring a whole system, cloud services |
| Disks | Every drive with how it is divided and how full; open, close, eject; rename; erase to exFAT, ext4 or FAT with a typed name and a tick to confirm. The drive Huginn runs from can't be changed, whatever is asked | Changing partitions, health (SMART) readings, disk images, encrypting a drive |
| Camera | Viewfinder, photo and video, 3 and 10 second timer, thirds grid, several cameras, last shot thumbnail; saves to Pictures/Camera and Videos/Camera | Not run with a real camera yet. Zoom, filters, resolution choice |
| Voice Recorder | One-button recording with pause, to Music/Recordings (.m4a); list with play, rename, show in Files, Trash | Not run with a real microphone yet. Level meter, trimming, choosing the microphone |

Tested without a display: the calculator's arithmetic, notes (create, save, trash), archives (including two hostile archives, both refused
with nothing written), photo rotation, the world clock, and the terminal running real shell commands. Tested only as rendered pictures:
every screen. Not tested: anything needing a click or a real desktop session.

## Huginn Office: Writer, Sheets, Slides

    python3 apps/huginn_app.py writer            # also: sheets, slides; add a file to open it

| App | Works now | Not yet |
| --- | --- | --- |
| Writer | Real pages (Letter, A4, Legal, A5; margins; headers, footers, page numbers), styles, fonts, lists with levels and checklists, tables, pictures, links, find and replace, spelling, printing, Word in and out (see "Office, pro round one") | Page columns; drawn shapes (their words come in), equations |
| Sheets | An Excel-compatible engine with about 120 functions; several sheets; frozen panes; formats; fill handle; sort, filters and charts; Excel files both ways with formulas, formats and charts | Icon sets; pictures on a sheet |
| Slides | A free canvas: text boxes, shapes and pictures anywhere, sized and turned, with smart guides; six layouts, six themes, backgrounds; bullets with levels; transitions and builds; presenter view; PowerPoint both ways and vector PDF | Motion paths, audio and video |

Each app keeps its own work in an open format: Writer in HTML, Sheets and Slides in JSON (`.hsheet`, `.hslides`).

### Other suites' files (the hybrid)

- `.docx`, `.xlsx` and `.pptx` are read and written by our own converters (`apps/huginn_docx.py`, `apps/huginn_xlsx.py`, `apps/huginn_pptx.py`).
- Older or rarer formats (`.doc`, `.odt`, `.rtf`, `.xls`, `.ods`, `.ppt`, `.odp`) appear only if LibreOffice is installed. It runs invisibly to
  turn them into the modern format, and our converters take it from there. LibreOffice's window never opens, and it is not in the package lists.
- A foreign file always opens as a copy in our format; the original is never written to. A notice lists what was not carried over.

What was tested, on the machine these were written on:

- Our converters against independent open-source libraries (python-docx, openpyxl, python-pptx): they read what we write, and we read what
  they write. 21 checks pass, including a file with an XML entity trick and a non-zip file, both refused.
- LibreOffice 's own reader opens the .docx, .xlsx and .pptx we write, and recalculates the spreadsheet correctly.
- The LibreOffice route for real: .odt, .doc, .ods and .odp each opened inside Writer, Sheets and Slides.
- The spreadsheet arithmetic (22 formula checks), document editing and saving, and Slides' PDF export end to end.
- NOT tested: opening our files in Microsoft Office itself, and anything that needs clicking in the real windows.

Playback uses Qt Multimedia. The machine these were written on has no sound system, and Qt Multimedia crashed there on load,
so real playback has not been heard or seen yet. The previews with `--demo` do not load it.

The App Store's `--demo` catalogue is illustrative: the app names are real Flathub apps, but the summaries, sizes and Verified
marks shown are sample values, not read from Flathub.

## Reproducibility

- Every apt source is pinned to snapshot.ubuntu.com at the SNAPSHOT timestamp in build.conf, for the build only.
  If the build host cannot reach that timestamp, pick a valid one or set SNAPSHOT="" to use the live archive. The
  image itself is pointed at Ubuntu's live archive and security archive at cleanup, with stale package lists refused
  again (`huginn_release.live_sources`; the build stops if a snapshot address is left); the installer and the
  updater's regular look do the same for systems installed before.
- What isn't from apt is pinned too: the browser and whisper.cpp to exact commits (BROWSER_COMMIT, WHISPER_COMMIT in
  build.conf: fetched by id and checked), Translate's 64 Python packages to versions and SHA-256s
  (config/hooks/30-translate.sh, pip --require-hashes), and first start's FFmpeg tarball to its SHA-256. Bump them
  deliberately. A vendor/huginn that isn't BROWSER_COMMIT stops the build (HUGINN_BUILD_LOCAL=1 for a local one).
- Optional parts that fail (dictation, IAMF, GTK menus, the portal fix, TPM unlock) stop the build unless
  ALLOW_DEGRADED=1; then what's missing is written in the manifest. config/build.local.conf is announced when read,
  and can't change the browser's repository or add an apt CA without HUGINN_BUILD_LOCAL=1.
- SOURCE_DATE_EPOCH comes from the last git commit, so file times in the squashfs and ISO are stable.
- out/*.manifest lists every package and version in the image, then the browser's and whisper.cpp's commits and
  anything left out; diff two manifests to see what changed. "Reproducible" means: the same commit, the same
  snapshot and the same pins give the same image; it hasn't been proved byte for byte across machines.
- The checksum beside the ISO is signed when SIGN_KEY names a GnuPG key (`.sha256.asc`); without one it proves
  nothing about who made the ISO, only that it arrived whole.

## Huginn OS updates itself

**Not signed (yet).** An update is whatever is on the branch the image was built from: Huginn OS trusts GitHub and
whoever can push to that branch, and runs the new version's own installer as root at the next start. Signing (a key
baked into the image, every tree checked before anything of it runs) is planned and on hold.

An installed Huginn OS brings its own parts up to date without a new image: the desktop, every Huginn app, the look,
the system's own files (helpers, services, rules, the sign-in and start-up screens' files) and the compositor
(`apps/huginn_osupdate.py`, 59 checks in `scripts/tests/osupdate_test.py`).

- **Where from.** The branch the image was built from (see "Releases" for which branch is which). The build records it in
  `/usr/share/huginn-os/SOURCE` (repository, branch, commit, date; `config/update.conf` names the first two, and no later
  update can change them, except from `huginn-os` to `stable`), and what each of the system's own
  files was when it was put there in `/usr/share/huginn-os/files.json`.
- **Look.** A timer (a few minutes after start-up, then every six hours) and Software Update ask GitHub for the
  branch's newest commit. Nothing else is sent.
- **Stage.** That commit's tree is fetched over HTTPS and checked (its pieces are there, every Python file
  compiles), and any Ubuntu packages its lists name that the computer lacks are installed, so an app that gains a
  dependency gets it. Nothing of the running system has changed yet.
- **Apply.** At the next start-up, before the sign-in screen, in a few seconds; or at once with Finish Now. Only
  files that differ are written, each swapped in whole. Files the version dropped are removed. The steps the image
  build does that are safe on a running system are done again (hooks marked `# On update: run`), and systemd, udev,
  the app list and the icon caches are told; the start-up picture and the boot menu are rebuilt only when their
  files changed. The new version's own copy of the updater does the installing, so a version can change how it is
  installed. If anything at all goes wrong at start-up it is kept (`problem` in the state, the details in
  `/var/lib/huginn-os-update/last-error.txt`), the update isn't tried again at every start-up, and Software Update
  says "Not put in yet", with why and a Try Again (no Restart: restarting wouldn't change it).
- **Restart to finish.** Software Update's banner belongs to the start-up it was asked for in (`restartBoot`, the
  kernel's boot time): once the computer has restarted it's gone. (Saved by an older Software Update, the file's
  time stands in.) Fetching Huginn OS doesn't raise it: the Huginn OS card says it's waiting for a restart, and
  stops once it's in.
- **Yours stays yours.** Your files are never touched. A few system settings files (`/etc/xdg`, the sign-in
  screen's, the network's and the like) are replaced only while they are still exactly what Huginn OS put there;
  once you or Settings change one it is left alone, and Software Update lists which.
- **Go Back.** Everything an update replaces or removes is kept, so Go Back puts every file back exactly (the test
  compares the whole made-up system before and after). The version gone back from isn't taken again by itself.
- **The compositor** is a compiled program. The tree carries a ready-built one (`prebuilt/`, 5 MB) noted as being
  for exactly its compositor sources; an update uses it only when that still holds and its bytes match its note.
  Otherwise the compositor is left as it is and Software Update says so. Whoever builds the image refreshes it:
  `python3 apps/huginn_osupdate.py prebuilt . <the built huginn-compositor>`.
- **Trust.** HTTPS to GitHub, one repository and branch named in a root-owned file, fetched by commit. It is not
  signed: it trusts GitHub and whoever can push to that branch. Signing releases is the next step if more people
  than the makers come to depend on it.
- **Checked against the image.** Run against a built image, the updater's idea of what goes where matched all 2,052
  files the image build had put in place, the generated look and settings files included; it differed only in the
  files added since, and in two stale files the build never removes.
- **Run for real.** On a copy of the built image, its own helper asked GitHub, found the next commit, staged it in
  4 seconds and applied it as the start-up service does in 4 more; afterwards the system matched that commit's tree
  with nothing left to write. Go Back returned it byte for byte (one checksum over 2,000 files, before and after).
  Then the copy was stripped of every trace of the updater, as an old installation would be, and the one-line
  switch brought it across from GitHub. Not checked: a real start-up on real hardware (the service's ordering
  before the sign-in screen is by systemd's rules, unrun), an installation really made from an old image, and a
  change to the compositor's sources travelling this way.
- **An installation from before this** has no record of what it is. One line in its Terminal brings it across
  (`scripts/switch-to-updates.sh` has the line and what it does); or install the newest image once.

Building an image: commit first, then `HUGINN_COMMIT=<that commit> scripts/build.sh …`, so the system knows which
commit it is. Ubuntu's own packages, Flatpak apps and firmware update as before (Software Update's other parts).

## Huginn OS moves with Ubuntu

The Ubuntu under Huginn OS moves to each new release in place (26.04 → 26.10 → 27.04 …): your files, apps,
settings and Huginn OS itself stay, with no new installation (`apps/huginn_release.py`; Settings › Software Update ›
Ubuntu). Pop!_OS and Linux Mint have their own upgraders for the same reason: Ubuntu's own (do-release-upgrade)
expects an Ubuntu desktop, its packages and its identity.

- **Which releases.** `/usr/share/huginn-os/ubuntu-releases` lists the Ubuntu releases this Huginn OS is made and
  checked for, oldest first. It comes with Huginn OS's own updates, so a release is offered only once Huginn OS has
  been checked on it, and every computer hears at once. How far a computer follows is its own choice: **each
  release** (every six months: the newest drivers, Mesa and kernel; the default, for studios that need them), **long-term
  only** (every two years, straight from one LTS to the next, as Ubuntu does) or **stay**. Releases go one at a time,
  in order: Ubuntu supports no skipping. One past its nine months is fetched from old-releases on the way through.
- **Getting ready** (the timer, a few minutes after start-up and every six hours, or Get It Ready): the new
  release's package lists and every package are fetched into a folder of their own beside the system
  (`/var/lib/huginn-os-update/release`; apt pointed at its own sources, lists and cache), so the running system and
  its apt see nothing of it. apt works out the whole move first, and the move is checked: nothing Huginn OS lists, nor the
  kernel, shim, GRUB, btrfs or cryptsetup, is taken away. Every package Huginn OS lists is in the new release. Every
  library the compositor asks for (read from the program itself) still comes from a package the new release has.
  Huginn's Qt parts are built for the new release's Qt. And there's room for the packages and for every file the move
  writes: the restore point taken first keeps the old files, so replacing one frees nothing.
  Packages a plain full upgrade keeps back (26.10's dbus, which newly needs dbus-broker) are named, so the move is
  whole. Other software sources (a PPA, Steam's) are left out: their packages are for the old release. Not on a
  metered connection, and never put in on its own.
- **The move** happens when someone chooses Move When I Restart, using systemd's offline updates. `/system-update`
  points at the folder, so the next start runs `huginn-os-move.service` in `system-update.target`, before anything
  else, with the start-up picture showing how far along it is. A waiting PackageKit offline update gives way, since
  the move brings everything up to date anyway. Another kind of offline update is never clobbered. A laptop on a
  battery under 40% isn't moved. In order:
  1. A restore point, "Before Ubuntu 26.10", kept until you remove it. Without one there's no move.
  2. The other software sources are turned off, the way apt knows: `Enabled: no`, or commented with why.
  3. The sources switch to the new release, with the lists fetched with them.
  4. apt's full upgrade, from what was fetched. If anything is missing and can't be fetched, nothing has changed yet: the sources and lists are put back and the restore point let go.
  5. Huginn OS's own files are put in place again from the newest tree. The packages may have replaced some, and the tree carries Huginn's Qt parts for the new Qt.
  6. Its identity is written for the new release.
  7. A restart.
- **When it goes wrong part-way,** apt gets one go at mending it (`dpkg --configure -a`, `apt-get -f install`, the
  upgrade again). If that fails too, the restore point becomes the system again and the computer restarts as it was;
  the half-moved one is kept aside until Software Update tidies it. Software Update says what happened and why.
  Afterwards, "Before Ubuntu 26.10" is among the restore points, here and in the start-up menu.
- **Qt parts per release.** Huginn's platform theme uses Qt's inner interfaces, so it's built for each Qt's minor
  version. A tree carries the image's own in `prebuilt/` and others in folders of their own
  (`prebuilt/qt-6.11/`; `huginn_osupdate.py prebuilt-qt-extra <tree> <built folder> <Qt version>`). Software Update
  picks the one for the system's Qt.
- **Identity.** `/etc/os-release` is now a file of its own. Through Ubuntu's link it was `/usr/lib/os-release`, which
  base-files replaces with Ubuntu's at its next update (a point release would have renamed Huginn OS "Ubuntu").

Ubuntu 26.10 ("Stonking Stingray", out since 15 October) was checked against the real archive. These figures are from a copy of the built image, with `scripts/tests/ubuntu_move_check.py`:
- 972 packages upgraded, 59 new, and 11 old libraries taken away. Qt goes 6.10 → 6.11, the kernel 7.0 → 7.3, Mesa 26.0 → 26.2, systemd 259 → 261, and Python 3.14.3 → 3.14.7.
- 2.1 GB is fetched, and 5.4 GB of files are written.
- All 219 packages Huginn OS lists are there, and nothing it needs is taken away. The compositor's libraries all keep their names.
- The checks pass and everything was fetched (1,031 packages, about 6 minutes), leaving the system's own sources and lists as they were.

Huginn's Qt parts were built against 26.10's Qt 6.11.2 (in a small 26.10 system made for it, as the image build does it) and are in `prebuilt/qt-6.11/`. They load in Qt 6.11, and `qt_look_test.py` passes all 43 of its checks with them. Huginn's apps open under 26.10's PySide6 6.11: Settings, Files, Notes, Calendar, Mail, Code, Writer, Photos, Archives and the App Store, and `code_glass_ui.py` passes 34 of 34. The made-up system's tests are `scripts/tests/ubuntu_move_test.py` (79) and the card's is `ubuntu_move_ui.py` (10).

Not done yet: the move itself, made on that copy of the image. It needs 6 GB of disk, more than this build machine has free. Until it's done, `ubuntu-releases` lists 26.04 alone, so no computer is offered 26.10. Once the copy has moved, everything in it checks out, and Huginn's apps pass their tests there, 26.10 is added and every Huginn OS on 26.04 that follows each release is offered it. Also not checked: a real computer's restart into `system-update.target`, and going back from a real btrfs restore point mid-move. Each piece of that is the restore points' and systemd's own, already used elsewhere.

## Known limits of Phase 1

- Scripts are syntax-checked and the package lists are verified against the 26.04 archive,
  but the first end-to-end build has not been run yet. Expect small fixes.
- (grub-mkrescue images didn't start with Secure Boot on. The ISO now does: see "Secure Boot, for real" under the installer.)
- (Phase 1 offered two sessions, KWin + Huginn Shell and Plasma. Both are gone: the sign-in screen and the session
  are Huginn's own compositor, see "KWin's gone" below.)
- Huginn itself is not in the image yet. It already runs on Linux through its per-user installer; Phase 2 wraps that as a system package.

## App style: glass and islands

Every app uses one style, chosen from four mockup rounds (the "D" set): no title bar, a rounded window tinted with the
app's own colour, light in that colour coming from the app's main island, and controls floating in islands like the
dock's. Each app has its own colour (`tokens.json`, `apps`; Welcome takes the realm's) and puts its main island where
its job needs it.

- Shared parts: `GlassWindow.qml` (frame, tint, glow, drag, window buttons), `Island.qml`, `Rail.qml`, `Seg.qml`,
  `IslandField.qml`. An app can also just list a `sidebar` and a `toolbar`: they show as a rail and an island.
- The glow is one gradient, not a blur, so it costs nothing to draw; a light grain (`grain.png`) over it hides the
  rings a soft gradient would otherwise show. Photos rounds its pictures in the app (`image://roundthumb`), not with
  a shader. Nothing in the apps needs a graphics card.
- All twenty apps are rebuilt.
- Built since, to match the mockups: Calendar's week view (events placed by time, clashes side by side); Terminal
  tabs (Ctrl+Shift+T, Ctrl+Shift+W, Ctrl+PageUp/PageDown; a new tab opens where the last one was); Notes headings,
  checklists and lists (plain marks in a plain file: "# ", "- [ ] ", "- "); Photos albums (folders inside Pictures) and
  favourites; Screenshot's frame (the screen freezes, you drag a frame, Enter captures); several sheets in one Sheets
  file, kept through Excel import and export.
- Known limits of those: a Sheets formula cannot read from another sheet; a CSV file holds one sheet; Calendar events
  have a start time but no length (drawn as one hour); Notes shows the marks as text, coloured, not as drawn boxes.
- Documents is also the text and code editor, and the default app for text files (Markdown stays with Notes). Files
  now covers the everyday jobs of a file manager. The Trash follows the freedesktop.org layout, so other file managers
  see the same Trash. Drives use `lsblk` to list and `udisksctl` to open and eject (`udisks2` is in the package list).
  A locked drive's password is piped straight to `udisksctl` and is not kept. "Always open with" is written to the
  user's `~/.config/mimeapps.list`. Thumbnails are kept in `~/.cache/huginn/thumbs` (trimmed past 5000).
  Video thumbnails need `ffmpeg`; network places need `gvfs-backends` and `gvfs-fuse` (all three are in the package
  list). Files talks to `gio mount` and answers its questions; a server's password goes down a pipe and is not kept,
  only the address is remembered. Computers on the network are found with `avahi-browse` (`avahi-utils`, in the
  package list); a Windows PC that doesn't announce itself that way won't be listed, but its address still works.
  Kate and Dolphin are still in the image until both apps have been used on the real desktop; then remove `kate` and
  `dolphin` from `config/package-lists/20-desktop.list`.
- Not built yet: the halo a window casts on the desktop (the window manager's job, not the app's), and edge resizing
  (only the bottom-right corner resizes). A playing video is not cut to the window's rounded corners.
- Files and the Documents editor are also tested by scripts that press keys and click in the off-screen window
  (208 checks of what Files does, 104 of its screen; 26 + 14 for Documents). Not tested, because they need a real
  desktop: the drag gesture itself (what a drop does is tested), a real USB stick and a real locked drive (the drive
  list and `udisksctl` were stood in for), Open in Terminal, and real network places: connecting was tested against a stand-in for `gio mount` that asks
  the same questions, so a real SMB or SFTP server is the first thing to try.
- The second set of apps (`apps/huginn_more.py`) and Mail (`apps/huginn_mail.py`) are tested the same way: 80 + 61 checks of
  the engines, 23 of their screens, 36 of the shared vault (against the browser's own vault code, both directions), and for Mail 131 + 31 against a small IMAP and SMTP server run on localhost over
  real TLS. Not tested, because the sandbox has none: a real mail provider, a real camera and microphone, a real
  format (the system calls were stood in for and checked), the systemd timer firing, and a live Open-Meteo reply
  (sample replies in its documented shape were used).
- One vault for the browser, Passwords and Mail (`apps/huginn_vault.py`; the browser side is its pull request #3,
  already in `vendor/huginn`). The file is the browser's own, `~/.local/share/SafariQt/SafariQt/passwords.vault`.
  Each program merges with what is on disk before it writes, under a file lock, so two of them open together don't
  undo each other. "Unlock once" works through a small helper that holds the vault key in memory only, on a socket in
  your login's runtime folder: it answers only your own user, and only programs run from the installed, root-owned
  Huginn files. What that does and doesn't protect against: another person's account can't use it; a program
  already running as you could, in principle, read a running app's memory with or without this helper. Turn
  "Unlock once" off in Passwords to have each app ask for itself.
- Mail holds its sign-ins in memory while it runs so it can keep checking for mail; the session going quiet after
  an hour doesn't stop that, pressing Lock in Passwords or the browser does (the mail already fetched stays readable).
- The helper's trust check needs the installed layout (`/usr/share/huginn-apps`, `/opt/huginn`): run from a source
  checkout, each app simply asks for the master password itself.
- Tested by rendering every app off-screen in dark and light, with no warnings. Not yet run on the desktop in the VM,
  so clicking, dragging, scrolling and full screen are untested.

## Icons and looks

- **App icons** (redrawn 2026-11-15, chosen on the design canvas: "smoked glass, all together, without the spark").
  Every app's icon is a tile of smoked glass (a squircle) with a picture of what the app is for, glowing in the
  app's own colour: the colour rises from deep at its foot to light at its top, glossy across its upper half, with
  a soft halo on the glass. The tile is thick glass (a lit top edge, a darker foot, a shadow under it), and a thin
  line of the app's colour runs along its bottom edge, as the dock's Ring. The apps seen most have richer pictures
  (the calendar's date, the clock's ticks, the lens's rings, papers in the folder). `scripts/make-icons.py` draws
  all 51 from the colours in `tokens/tokens.json` (SVG, plus PNG at 256, 128, 64 and 48) into
  `config/overlay/usr/share/icons/hicolor/`, named `huginn-<app>`; the `.desktop` files and the dock use them.
  Change a picture in that script and run it again.
- **Folders and files.** The same script writes the **Huginn icon theme** (`usr/share/icons/Huginn`, inheriting
  Breeze for everything else, set for KDE's parts and GTK): folders as smoked glass tinted with Files' blue with what
  they hold glowing on the front (Documents, Downloads, Music, Pictures, Videos, Desktop, Home, Templates, Public),
  and the common kinds of file as smoked-glass pages with their kind glowing on them and a label in its colour (text,
  PDF, pictures, music, video, archives, documents, sheets, slides, code, web pages, programs). Lists get plainer
  drawings at 24 and 16 pixels.
- **The whole icon theme (2026-11-19), in place of Papirus.** The Huginn theme now covers what Papirus did, in
  about 5 MB instead of 260: more folders (Remote, Recent, Favourites, Development, Games, Cloud), the Bin (empty and
  full) and Huginn's mark for `start-here`; **devices** (drives, SSDs, USB sticks, SD cards, discs, screens, laptops,
  phones, keyboards, mice, game pads, printers, scanners, cameras, webcams, headphones, speakers, microphones,
  servers, batteries, routers) and the **dialogs' and security pictures** as lit objects on nothing (the app
  pictures' look without the tile, which is for apps); more kinds of file (e-books, fonts, calendars, contact cards,
  disc images, .deb and Flatpak packages, Markdown, more code, pictures, music and video). Every **action and
  -symbolic icon** (toolbars, menus, GTK's symbolic set: over 500 names) is one of Huginn's own line glyphs:
  `scripts/icon_symbols.py` runs the drawing code in `shell/qml/Glyph.qml` with a context that writes down what it
  draws, outlines every stroke into one filled shape and writes it with KDE's colour-scheme class, so Qt apps draw
  them in the scheme's text colour and GTK recolours them itself. Glyph.qml gained the glyphs this needed (copy,
  paste, cut, save, bold, italic, link, reply, eject, the window buttons, volume levels…), which the shell and apps
  can use too. Breeze stays underneath for anything not drawn.
- **Other apps' icons on Huginn's glass.** `apps/huginn_iconwrap.py` takes each installed app's own icon (from
  hicolor, Flatpak's exports, Breeze or pixmaps) and puts it on Huginn's smoked-glass tile: an icon that's already a
  square tile is cut to Huginn's squircle and takes its glass edges; any other shape sits on the glass at the size
  Huginn's pictures look, with a soft shadow, the glass glowing in the icon's own main colour. The build does every
  app in the image (`/usr/share/icons/Huginn/wrapped/apps`); the shell does each user's new ones (apt, Flatpak, a
  `.desktop` file of their own) into `~/.local/share/icons/Huginn` within seconds of their arrival. They're kept
  under the icon's own name, so every program asking the theme for that icon gets the wrapped one, and the dock and
  start menu show them as whole tiles like Huginn's own.
- **App icons, round five.** The pictures are solid objects with depth: a soft light from the upper left across
  them, a lit rim along their top edges and a shaded one along their foot, and their white details standing a
  little proud with a small shadow in the object's own deep colour (`picture()`, masks keep each effect to its part).
  Redrawn: Maps (a folded map under its pin), Disks (a drive with its partitions), Video (a screen with its play
  button and scrubber), Shortcuts (a bolt on stacked cards), Phone (with its signal). Terminal and Reminders keep
  their own drawings.
- **The two marks.** `branding/huginn-os.svg` is the system's logo (since 2026-12-11 Sunna's: a white sun half
  risen over the water on an amber-to-coral tile; before that a white raven on a vivid aurora tile; shown in
  Welcome) and `branding/huginn-browser.svg` the browser's (the same raven in deep indigo on a pale aurora tile). The
  raven is a soft, rounded drawing made for these icons. The browser carries its icon itself (pull request #4).
- **Layouts.** Apps no longer share one "list on the left, detail on the right" screen. Reminders is four counters
  over a ruled page with the lists as tabs; Phone is the phone itself with its actions around it; Games is a console-style carousel that takes the colour of the game in front; Podcasts is a
  shelf of covers with a floating player; Translate is stacked, with the languages on the fold; Passwords is a
  cabinet of tiles that open into a card; Contacts is a wall of round portraits under their letters. Writer,
  Sheets, Slides, Documents, Archives, Notes and Photos each open on their own drawn start screen.
- **The browser is one of the desktop's apps.** On Huginn OS it starts in its Islands look (Settings > Appearance >
  Window Look in the browser; Classic is still there), made of the same glass as these apps: their tint, their light
  from below, their island colours, with close, minimise and zoom together in a pill. With its Appearance on System it
  follows the desktop's light or dark, and until a realm is picked in the browser it wears the desktop's; both change
  as you change them in Settings (it reads `~/.config/huginn-shell/settings.json`). Its own menus (File, Edit, View,
  History, Bookmarks, Window, Help) are in the top bar's menu under its name, answered the way these apps answer
  (`org.huginn.App.p<pid>`). Its toolbar groups are the islands' size (40 tall, 12 from the edge), and its Web
  Inspector opens in a window of the desktop's kind. The browser's pull requests #4 and #6. Checked in the nested
  session, dark and light, two realms, commands picked from the bar, and a stress run under the session's own Qt
  settings (about 1,700 driven steps, 1,200 random key presses, eight repeated sessions: no errors, memory level);
  not on real hardware.
- **Light and dark reach the apps that are open.** Changing light, dark or the realm rewrote KDE's colours
  (`apps/huginn_look.py`) but, since Plasma's own tool left the image, told nobody: Qt and KDE apps kept the old
  colours, and web pages inside them the old light or dark, until started again. It now sends KDE's own notice
  (`org.kde.KGlobalSettings.notifyChange`). The browser passes it on to the pages it has open.
- **A menu closed with Escape no longer eats the next pointer move.** The first motion after a menu's grab ended was
  dropped (Smithay puts the pointer back and discards the event), so a single jump followed by a press (a tap
  elsewhere on a touchpad, a tablet, a remote desktop) landed where the pointer used to be. The compositor sends that
  motion once more (`input_handler.rs`: `settle_pointer`). Checked in the nested session.

## The third set of apps

`apps/huginn_reminders.py` (Reminders) and `apps/huginn_extra.py` (the rest). Each is a front for something the
system already does; when that thing isn't installed or reachable the app says so in plain words.

| App | What it does | What it leans on | Not yet |
|---|---|---|---|
| Reminders | Lists; Today, Scheduled, All, Flagged, Done; a new one typed as you'd say it ("Call Sam tomorrow 9am", "rent 1 dec", "in 2 weeks at noon"); notes, repeats (ticking one off moves it to next time); details sheet. The shell announces a reminder when it comes due whether or not the app is open. Calendar shows reminders that have a day; Notes ("remind me about this line") and Mail ("remind me about this") add to it; the dock shows how many are due Search across every list; put one off (an hour, this evening, tomorrow, next week) | Nothing: one JSON file, locked while written | Subtasks, sharing a list, snoozing from the notification itself, location-based |
| Phone | Devices near you; pair (a code on both screens to compare), send files (also "Send to Phone" in Files), send the clipboard, send a note or a web address (a link opens on the phone), ring a lost phone, ping, battery level; from the phone: its notifications (with their buttons and replies), calls (in the island), files, links, words and its clipboard | Huginn's own link, `apps/huginn_phoned.py` (KDE Connect's protocol); the phone needs the free KDE Connect app, same network | Reading whole text conversations, browsing the phone's files, using the phone as a remote or to control music here |
| Print & Scan | Printers with their state and the usual one; print a file with copies, both sides, page ranges, paper size, black-only, sideways, fill-the-page ("Print…" in Files); the queue, with cancel. Scanners: scan pages one after another in colour or grey at three qualities, drop a bad page, save all as one PDF at the paper's true size in Documents/Scans, then send it by Mail | CUPS (`lpstat`, `lp`) and SANE (`scanimage`); driverless network and USB devices appear by themselves | Adding a printer that needs a driver or an address typed in, which tray, ink levels, document feeders and both-sides scanning, text recognition (OCR) |
| Maps | A map you can drag and zoom; search for a place or address; kept places; directions by car, bike or foot with the route drawn and each turn written out; km or miles; opens `geo:` links. Where you are only when you press its button (GeoClue: nearby Wi-Fi networks sent to beacondb.net once, said beside the button) | OpenStreetMap: its tile, search (Nominatim) and routing servers. These are run by volunteers for light use: for a distro with many users, point `/etc/huginn/maps.json` at your own (`{"tiles": …, "search": …, "driving": …, "cycling": …, "walking": …}`) | Offline maps, public transport, live traffic, "where am I", satellite pictures |
| Podcasts | Follow shows by name or feed address; episodes newest first; play, skip back 15 / forward 30, seek; playing speed (0.8× to 2×); keep an episode in `~/Podcasts` to play offline; remembers where you stopped and what you've played; checks for new episodes | Each show's own feed. Finding a show by name asks Apple's public podcast directory (only the words typed are sent) | A queue, chapters, keeping new episodes automatically, playing on in the background with the window closed |
| Books | A shelf of your EPUB books (from `~/Books`, Downloads, Documents) with covers and how far you are; a clean reading column; letter size; glass, sepia, white or black paper; a contents list from each part's heading; the book's own pictures, scaled to the column; reopens where you stopped. Opening a book can't fetch or run anything: only pictures from inside the book file are shown, and links, styles and scripts are dropped | Nothing (reads the files itself) | Search, highlights and notes, books locked by a shop (DRM), PDF (that's Documents), MOBI |
| Translate | Type or paste on the left, read on the right; swap; copy; earlier translations (kept in a file only you can read, with Clear and Don't Keep); translate a whole text file into a new file beside it ("Translate…" in Files); a language-pack manager that can also add a pack from a file you already have. Nothing typed ever leaves the computer; fetching a pack is the only network use | Argos Translate, which Ubuntu doesn't package: `config/hooks/30-translate.sh` puts it in the image from PyPI, asking for the CPU-only build of PyTorch (the ordinary one brought graphics-card libraries and measured 5.5 GB here; the CPU-only size wasn't measurable from the sandbox, expect 1 to 2 GB). If it can't be fetched the image is built without it and the app says so. Delete that file to leave Translate out | Detecting the language, translating files or web pages, speaking the result |
| Screenshot: Record a Video | Records a screen or a window, with what the computer is playing ("Sound: On/Off"; it carries on silently if sound can't be captured), to a video in Videos/Screen Recordings; the desktop's own picker asks what to share, so nothing is captured unasked | The desktop's screen-sharing service (xdg-desktop-portal), PipeWire and GStreamer, driven by `apps/huginn_screencast.py` | The microphone, recording just an area, a pause button, showing clicks |
| Games | Installed games from Steam, and from Epic, GOG and Amazon through Heroic, appear by themselves (name, cover, size, hours, last played); add your own Windows or Linux games by picking the program or dropping it in; a rail to see one shop at a time or what's running; Play / Stop; a profile per game of your own: compatibility layer (any Proton Steam has, Wine, or run directly), launch arguments, environment variables, performance overlay (MangoHud), GameMode, sync mode, the game's language, skip in-game videos, DLL preferences; each Windows game gets its own bottle; Steam accounts with what each has played here, and switching between them |

### Games

"The big screen": one game at a time stands large in the middle of the window, with the next ones peeking in from
the sides like a console's home screen, and the whole window takes on the colour of the game in front. Under it are
its name and one Play button. The shops are chips above (Everything, Steam, Epic, GOG, Amazon, Yours, each with its
count); a film strip along the bottom jumps to any game. Left and Right move, Enter plays, the wheel turns the reel.
A game's profile is an island that slides in on the right. A game with no cover from its shop gets a poster drawn
from its name, so no two look alike; nothing uses shader effects, so it also draws without graphics acceleration.

- **Steam games** are started by Steam (`steam://rungameid/…`), so Steam's own Proton, cloud saves and overlay keep
  working. A profile for a Steam game can't be pushed into Steam from outside, so the profile makes the Launch
  Options line (`… gamemoderun mangohud %command% -args`) with a Copy button and a button that opens the game's
  properties in Steam.
- **Epic, GOG and Amazon games** come through [Heroic](https://heroicgameslauncher.com), the free launcher that signs
  in to those three shops. Games reads Heroic's own lists (`legendaryConfig/legendary/installed.json`,
  `gog_store/installed.json`, `nile_config/nile/installed.json`, names from `store_cache/*_library.json`, play time
  from `store/timestamp.json`, covers from Heroic's `images-cache` when Heroic has already saved them) in
  `~/.config/heroic` or the Flatpak's folder, and starts a game with `heroic --no-gui heroic://launch/<shop>/<id>`
  (`legendary`, `gog` or `nile`). Heroic keeps those games' settings, so their profile only says so and opens Heroic.
  Signing in to the shops happens in Heroic; Games never sees those accounts.
- **Your own games**: a Windows program runs with the newest Proton that Steam has installed (through `umu-run` if
  that is installed, otherwise Proton's own `proton run`), or with Wine; a Linux program runs directly. Each Windows
  game's bottle is `~/.local/share/huginn/games/bottles/<id>`; what a game printed is in `games/logs/<id>.log`.
- **Steam accounts**: read from Steam's `loginusers.vdf` and each account's `localconfig.vdf`. Switching closes Steam
  (`steam -shutdown`), marks the other account as the most recent one (and `AutoLoginUser` in `registry.vdf`), and
  starts Steam again; the first change keeps a copy as `loginusers.vdf.before-huginn`. **Games never sees or stores a
  Steam password**: if Steam doesn't remember the account, Steam asks in its own window.
- Nothing is asked of any shop's servers, so games you own but haven't installed, and an account's worth, aren't shown.
- **Steam is in the image** (since 2026-11-29, asked for in testing): Ubuntu's `steam-installer` (multiverse), with the
  i386 architecture added by the build and the 32-bit Mesa (GL and Vulkan) it and older games need. They're listed in
  `config/multiarch.list`, not `config/package-lists/`: Software Update from before 2026-11-30 reads only the latter
  and can't add an architecture, so it refused the update ("Unable to locate package libvulkan1:i386", seen in
  testing). Software Update since adds i386 first (`install_packages`), so a system updated from an older one gets
  Steam at the update after the one that brings this. Ubuntu's package
  no longer asks for Valve's agreement in debconf (dropped in 1:1.0.0.54+repack-2ubuntu4); Steam shows Valve's terms
  itself when it first runs and fetches its client. **Not in the image**: Heroic (on Flathub as
  `com.heroicgameslauncher.hgl`; not in Ubuntu's archive) and Wine. Install either and Games picks it up.
  `mangohud` and `gamemode` are in (`46-huginn-games.list`).
- **The Game Mode app** (`huginn_gamemode.py`, `GameMode.qml`): the way into Game Mode from the app list, what's
  ready for it (Steam run once on the desktop, gamescope), and **Decky Loader** (SteamDeckHomebrew's): its
  `PluginLoader` from the latest release, checked against the SHA-256 GitHub's API gives for the asset, kept in
  `~/homebrew/services`; `huginn-game-session` starts it with Game Mode, as the user (not root, unlike SteamOS: the few
  plugins that need root don't work), and `.cef-enable-remote-debugging` is put in Steam's folders only while it's on.
- **Steam from Flathub** (what "Get Steam" installs): its games run in its sandbox, where the system's `mangohud` and
  `gamemoderun` aren't, so a profile's Launch Options line never names them there: the overlay is `MANGOHUD=1`
  with Flathub's MangoHud Vulkan layer (`org.freedesktop.Platform.VulkanLayer.MangoHud`, for Steam's runtime
  branch, which the App Store installs with Steam), and GameMode comes by itself (above). Controllers: Valve's
  udev rules (`/etc/udev/rules.d/60-steam-input.rules`, `60-steam-vr.rules`, MIT, from
  ValveSoftware/steam-devices) are in the image, since the Flatpak can't bring them and Ubuntu only has them in
  multiverse; they give the person at the computer Steam Input's access to controllers (hidraw) and `/dev/uinput`.
- Tested (116 + 27 checks, dark and light): against a made-up Steam folder (libraries, manifests, cover cache,
  accounts, play time, four Protons), a made-up Heroic folder (all three shops, DLC, broken files), and stand-ins for
  `steam`, `heroic`, `wine`, `mangohud` and `pgrep`; starting, stopping, a game that fails at once, and account
  switching all ran for real against those. **No real Steam, Heroic, Proton or Wine, and no real game has been
  started.** Heroic's file layout and launch address are as its own project and other launchers document them, not
  seen on a real install. First things to check on a real computer: that Heroic's lists are read and its games
  start, that `proton run` starts a game outside Steam on this image, and that Steam honours the account switch.

What was and wasn't tested (102 + 32 checks, plus every screen rendered in dark and light):

- Reminders: everything, including the typed-line parser (16 phrasings), two windows at once, and the links to
  Calendar and Notes. The shell's announcement was tested as a function; the notification itself appearing was not.
- Print & Scan: against stand-ins for `lpstat`/`lp`/`cancel` and `scanimage` that answer in the real tools' formats
  as I know them. **No real printer or scanner.** The first thing to check on real hardware is whether those formats
  match. (Phone: see "Phone's own link" below; it needs UDP 1716 and TCP 1716-1764 open if a firewall is on.)
- Maps, Podcasts: against a small web server on localhost answering in the shapes of Nominatim, OSRM, Apple's
  directory and an RSS feed. **No live server**, and the map tiles have never been seen drawing (the sandbox is
  offline). The map uses Qt's own map component with OpenStreetMap's tile server set as a custom host.
- Books: against EPUB files made by the test. No real shop-bought or library book.
- Translate: the app's own features against a stand-in translator, **and the real Argos Translate, installed in the
  sandbox, through the app's wrapper**: it loads, reports no languages, fetches the real list of 100 packs, and refuses
  a file that isn't a pack. What the sandbox's network blocked was downloading a pack (argos-net.com), so **no real
  sentence has been translated here**.
- Record a Video: only the app's side (start, stop, cancel, failure) against a stand-in recorder.
  **`huginn_screencast.py` has never run**: the sandbox has no desktop session, PipeWire or python3-gi. It is written
  to the portal's published interface and is the piece most likely to need a fix on first use.
- `config/package-lists/45-huginn-more-apps.list` holds the packages these need. Checked against Ubuntu 26.04's
  archive: `python3-pyside6.qtlocation` and `qml6-module-qtlocation` exist there, and `qt6-location-plugins` (the
  OpenStreetMap map plugin, which Maps needs) was added. The others are long-standing Ubuntu names but weren't each
  looked up; if the build stops on one, that line is the one to fix.

## The fourth set of apps

Eleven more, each with a layout of its own and its own colour (`tokens/tokens.json`). Plain text and code open in Code (below); anything with formatting belongs in Writer.

| App | The look | What it does | Leans on |
|---|---|---|---|
| Messages | "The people strip": faces along the top, the conversation as a river of bubbles, one floating writing island | Chat over [Matrix](https://matrix.org) with anyone on any Matrix app or server. Sign in with your Matrix address; the sign-in (an access token, never the password) and this device's encryption keys are locked in the Passwords vault. Chats you start are end-to-end encrypted; files are encrypted too in encrypted chats; invitations with Join / No; earlier messages; `/me`; leave a chat. A notice for a new message says only who it's from unless you turn on the words. Like Mail, it keeps listening with the window closed (switch in Account) and the session starts it at login | `python3-matrix-nio`, `python3-olm` |
| Authenticator | "The dial wall": a round countdown dial per account | Two-factor codes (TOTP and HOTP). Add by scanning the screen while a site shows its QR code, by pasting an `otpauth://` link or a QR picture, by dropping a picture, by typing the key, or a whole Google Authenticator export at once. Codes live in the vault (drawer `otp`), so one unlock opens Passwords and Authenticator together, and Passwords shows a site's current code on its login | `zbar-tools` (reading QR codes) |
| Privacy Report | "A week in ink", in black and white | Four lanes for the last seven days (camera, microphone, screen sharing, location), what is in use right now, which programs connected to other computers and to how many places (with Look Up), and how many trackers the Huginn browser stopped. A small notebook started at login writes it down; kept 30 days in `~/.local/state/huginn`, never sent anywhere | PipeWire (`pw-dump`), `ss`, GeoClue over D-Bus, the browser's own tracker log |
| Feeds | "The magazine": every story a card in a grid, each site with its own colour band and chip, the newest unread story as the big card; plain, large type on solid cards; a story opens as one wide, calm column with A− / A+ letter size (remembered) | Follow a site by its address (its feed is found for you: RSS, Atom, JSON Feed), Today / Everything / Starred / one site at a time, minutes to read, stars, read and unread, OPML in and out, checks every 30 minutes and asks only for what changed. Pictures, scripts and styles in a story are never loaded | Nothing (each site's own feed) |
| Money | "The wallet" | Your banks' own statement files (CSV in the usual layouts, OFX, QFX), skipping ones already in; categories guessed, with your own "always put this shop here" rules; monthly budgets; goals as jars; what comes round every month; a "safety net" ring of how many months your savings cover. One file only you can read. It never signs in to a bank, on purpose | Nothing |
| Shortcuts | "Recipe cards" | When: pressed, at a time on chosen days, at login, a drive or phone plugged in, joining a Wi-Fi network, battery low. Do: open an app, site or file, a notice, wait, copy new photos into Pictures/Imported, a backup, the volume, Wi-Fi on or off, a command. Six ready-made ones. A shortcut can sit in the apps menu. A light watcher started at login runs them | `wpctl`, `nmcli` |
| Clips | "The cutting room" (see "Code and Clips Pro" below) | A multi-track video editor on MLT | MLT (`melt`, `python3-mlt`), ffmpeg |
| Characters | "The type case": drawers on the left, a tray of characters, a big lens above | Every emoji, with skin tones and their names, and arrows, maths, money, punctuation, accented letters, Greek, shapes and signs; search by name; click to copy; recent and starred | Unicode's emoji list from `unicode-data`, or the copy bundled in `apps/data/emoji.json` (from [unicode-emoji-json](https://github.com/muan/unicode-emoji-json) 0.9.0, MIT, licence beside it); Python's Unicode database for the rest |
| Fonts | "The proof sheet": a sheet of warm paper with every family setting your words on a ruled line | Your own words and size on every font; a specimen page with every style, a size waterfall and the letters; try a .ttf, .otf or a font site's .zip before installing it; install for yourself (no password) into `~/.local/share/fonts`; remove what you installed; stars; monospace view | `fontconfig` (`fc-list`, `fc-query`, `fc-cache`) |
| Screen Sharing | "Two doors": this computer on the left, someone else's on the right | One button shares this screen with a fresh password for the share (12 letters and digits, none that look alike; it lasts until sharing stops), its address and its certificate's fingerprint written large to read out over the phone, who is connected, which screen to show, a new password, and Stop. Sharing never outlives the window. Any Remote Desktop app can connect (Windows' own, Microsoft's Windows App on a Mac or phone, FreeRDP). The other door opens another computer's screen, remembering addresses and names but never passwords | Huginn's compositor's own RDP server (`compositor/src/rdp.rs`, IronRDP), FreeRDP's viewer `sdl-freerdp` (`freerdp-sdl`) |
| Help | "The field guide": one big question in the middle, guides on shelves with each app's icon, and the window turns the colour of the app you're reading about | 59 short guides (`apps/help/*.md`), one per app plus "Getting started" and "What goes online", searchable in your own words, each with a button that opens its app. `huginn_app.py help mail` opens straight at Mail's | Nothing |

New glyphs (`chat`, `bolt`, `wallet`, `smile`, `type`, `help`) are drawn in both `Glyph.qml` files, the eleven icons in
`scripts/make-icons.py`, and the packages are in `config/package-lists/47-huginn-new-apps.list`. At login,
`huginn-session-apps` now also starts Messages in the background (it leaves at once without an account), Shortcuts'
watcher and Privacy Report's notebook. Fonts opens font files, Feeds `feed:` links and feed files, and Money
statement files by default (`/etc/xdg/mimeapps.list`). The build now also installs Help's guides, the emoji list and
the windows' grain picture (`qml/grain.png`, which the image had been missing).

What was and wasn't tested (all on this sandbox, every screen rendered in dark and light with no QML warnings):

- **Messages** (41 checks) against a **real Matrix server** (Synapse) on this machine, with a second person played
  by a separate Matrix client: signing in (bad address, wrong password, new vault), starting an encrypted chat, the
  other person joining, messages decrypted both ways, encrypted files both ways and decrypted into Downloads,
  invitations, notices without the words, restart and unlock from the vault, sign-out. One more check: if this
  device's keys aren't ready, a message to an encrypted chat is refused with a reason, never sent in the clear.
  **Not tested against matrix.org or any public server.** Not yet: verifying the other person's device (emoji
  check, cross-signing), reading messages encrypted before this device signed in (key backup), servers that only
  allow signing in through a web page, replies, reactions and edits, calls.
- **Authenticator** (47 checks): code arithmetic against RFC 4226 and 6238's own test values, every way of adding,
  a hand-made Google Authenticator export, the vault, and Passwords showing the code. Reading a real QR code needs
  `zbarimg`, which wasn't in the sandbox, so only its output handling was tested. Not yet: the browser filling codes
  in for you, Steam Guard codes.
- **Privacy Report** (20 checks): against recorded `pw-dump`, `ss` and `/proc` output. **Not run on a live desktop**:
  the first thing to check is that PipeWire's own words for camera, microphone and screen streams match. The
  location service only says when location is in use, not by whom.
- **Feeds** (49), **Money** (51), **Shortcuts** (55): against a local web server (RSS, Atom with XHTML, JSON Feed,
  discovery, not-modified answers, OPML), statements in four banks' layouts and OFX (SGML and XML), and simulated clocks,
  drives, phones, Wi-Fi and battery. Shortcuts' watcher was never left running through a real login.
- **Clips** (44): a **real export through ffmpeg** of clips of different sizes, an upright one and a silent one, with
  soft cuts and captions, checked with ffprobe (length, sound, size); a second export doesn't overwrite, Stop leaves
  nothing behind. Playing in the window (QtMultimedia) was not tested: it can't run off-screen.
- **Characters, Fonts, Screen Sharing, Help** (74 checks + 45 on-screen): Unicode's emoji-test format and the bundled
  list, tones, copying and the clipboard; Fonts installing a real font and a font site's .zip (paths inside the zip
  are never trusted, Mac junk skipped), listed by fontconfig, then removed, with system fonts refused; Screen Sharing
  against a stand-in for `sdl-freerdp` (a password handed to the viewer on its input so it never shows in the
  process list). Sharing this screen is the compositor's own since 2026-11-27: see "Screen Sharing from the
  compositor". If you turn on the firewall (`ufw`, installed but off), allow port 3389.
- Help: every app has a guide and every guide's app exists (checked by the test), and the guides' button names were
  checked against the apps' own.

## Code and Clips Pro (round 1 of several)

**Code** (`apps/huginn_code.py`, `qml/Code.qml`), "the workbench", in glass panels: a slim rail of tools on the left
(files, project search, Git, problems, tests, the outline) beside the panel it opens, open files as pills floating
across the top, the code on a deeper pane of Code's indigo glass, a terminal that slides up beneath it, and the status
line as small islands along the bottom. Text and code files open here by default (`mimeapps.list`); Documents now
reads PDFs only and hands anything else to Code. One Code at a time: opening a file while it runs sends it to the open
window.
- Editing: per-tab undo, syntax colouring for ~25 languages (block comments, Python's triple quotes, decorators,
  types, function names), the file's own indentation, Enter keeps and adds indent, brackets and quotes close
  themselves, Tab / Shift+Tab indent lines, Ctrl+/ comments, find and replace with case / whole word / pattern,
  word wrap, letter size, the file's encoding and line endings kept, a file changed on disk is taken in when nothing
  was typed here and asks first when something was.
- Getting around: Ctrl+P quick open (fuzzy, honours `.gitignore`), `>` commands, `:` line, `@` symbol; a command
  palette (Ctrl+Shift+P) with every action and its key.
- Project: a file tree with Git colours, new / rename / Trash, search across the project with ripgrep, replace in
  every file it found (open files change in their tab, undoably).
- Git: branch, changes, a diff for each file, stage / unstage / throw away (asks first; a new file goes to the
  Trash), commit (stages everything when nothing is), pull and push (a sign-in prompt can't appear, so it says to
  run the command once in the terminal), change bars beside the line numbers.
- Language servers, the same ones VS Code uses, over LSP: completions as you type, problems underlined and listed,
  hover (Ctrl+I), go to definition (F12, Ctrl+click, across files), format. Python's (pylsp) is in the image, quiet
  about style (pyflakes on, pycodestyle off); clangd, rust-analyzer, gopls, typescript-language-server,
  bash-language-server and others are used when installed. Without one: word completions and Python / JSON checks.
- Run (F5): saves, then runs the project its usual way (make, cargo run, go run ., npm run dev/start, CMake,
  Django) or the file in front, in the terminal; `.huginn-run` holds your own command.
- Tested (69 + 23 checks): against a real Git repository, ripgrep and a **real Python language server** (pylsp:
  problems, completions, hover, definition in another file, problems following your typing), the hand-over to a
  running Code, and on screen: typing helpers, palette, find, commit, project search and a real shell in the
  terminal. Not yet: a debugger (DAP), rename and references, multiple cursors, split editors, a minimap, extensions.

**Clips Pro** (`apps/huginn_clips.py`, `qml/Clips.qml`), "the cutting room", now on **MLT**, the engine behind Kdenlive
and Shotcut. The project is JSON; Clips writes it as an MLT project that both the viewer and the export read, so the
picture is exactly what will be made. The first Clips' projects are carried over.
- Library with bins, thumbnails, durations, 4K badges and **proxies** (540-line stand-ins for smooth 4K editing;
  exports use the originals).
- Timeline: as many video tracks (stacked, for picture-in-picture, logos and titles) and sound tracks as you like,
  with hide / mute / lock; drag to move with snapping, drag ends to trim, ripple, blade tool and cut at playhead,
  duplicate, markers, zoom, undo and redo; waveforms on sound and thumbnails on video.
- Place: size, position, turn, see-through, crop, fades, **keyframes** (◆ at the playhead) for size, position,
  see-through and volume.
- Colour: exposure, contrast, saturation, white balance, tint, shadows / midtones / highlights **colour wheels**,
  **LUTs** (.cube), and scopes (waveform, vectorscope, histogram) of the current frame.
- Effects: blur, sharpen, vignette, black and white, mirror, flip, video denoise. Speed ¼× to 8× with pitch kept.
- Sound: volume and fades per clip, noise clean-up, **music ducking under voices**, loudness evened out for the web
  (EBU R128, −16 LUFS) when making the video.
- Titles: lower third, big title, heading, subtitle; size, colour, alignment, placement, band and shadow.
- Transitions on the same track: cross dissolve and eight wipes (patterns drawn for Huginn, `apps/data/lumas`); they
  borrow footage beyond the cut, and where there is none the clips overlap, as Final Cut does.
- Export presets: H.264, H.265, AV1, ProRes 422 HQ, AAC and WAV, at the project's size, 4K, 1080p, 720p or half, in
  three qualities, never over another file, stoppable. Save as an MLT project for Shotcut or Kdenlive.
- Viewer: frames pulled through MLT's Python bindings at the project's rate on their own thread (late frames are
  skipped), sound through MLT's audio output started at the same moment. Without the bindings, the viewer shows the
  exact frame under the playhead rendered by `melt`, and says that playing needs `python3-mlt`.
- Tested (54 checks without the bindings, 56 with; 16 on screen): with real footage, the model (blade with
  keyframes, ripple, snapping, overlaps refused, the transition overlap), the MLT project (every filter it uses
  present, ducking keyframes on the music), **real exports through melt** checked with ffprobe (size, length, sound,
  the black-and-white grade visible in the pixels), sound-only export, stopping, saving the .mlt; the live viewer
  rendering and playing at about 26 frames a second on this 2-core sandbox, dragging and the blade on screen.
  **Not heard**: the sandbox has no sound device, so playback sound (MLT's `sdl2_audio`) is untested; picture and
  sound are started together and kept by the clock, not locked to each other, so long plays may drift slightly.
  Not yet (later rounds): multicam, motion tracking, stabilising, speech-to-text captions, curves, masks, nested
  timelines, audio mixer and effects, GPU effects.

## Settings, Software Update, Online Accounts, photo editing and Easel

**Settings** is now the whole system's settings: 17 pages in a rail of coloured tiles, each page in its own colour
(the window's light takes it on), and a search that finds any setting. Each page talks to the tool the system already
uses, so changes made elsewhere show here too:

| Page | Tool | What it does |
|---|---|---|
| Wi‑Fi & Network | NetworkManager (`nmcli`) | networks in range, join (password on stdin, never in the process list), hidden networks, details, VPN from WireGuard/OpenVPN files, hotspot, airplane mode, saved networks |
| Bluetooth | BlueZ (`bluetoothctl`) | power, visibility, scan, pair, connect, forget, battery levels |
| Online Accounts | `huginn_accounts.py` | see below |
| Displays | KWin (`kscreen-doctor`, `kwinrc`) | a map to drag screens, resolution, scaling, refresh, rotation, main screen, brightness (`brightnessctl`), night light |
| Sound | PipeWire (`pactl`) | output and input devices and levels, a test sound, every app's own volume |
| Battery & Power | UPower, power-profiles-daemon, PowerDevil (`powerdevilrc`) | charge, health, cycles, power mode, screen-off and sleep times, lid and power button |
| Keyboard & Mouse | KWin's input devices over D-Bus, `kcminputrc`, `kxkbrc` | layouts, Caps Lock, Compose, key repeat; per device speed, natural scrolling, tap to click, left-handed |
| Date & Time, Language | `timedatectl`, `plasma-localerc` | time zone, network time, 24-hour clock; language and formats with a live sample |
| Users | AccountsService over D-Bus, `passwd` on a pseudo-terminal | picture (drawn initials or a photo), name, password, other people, administrators |
| Default Apps | `mimeapps.list`, `~/.config/autostart` | a tile per kind of file; apps that open at sign-in |
| Privacy & Security | ufw, Flatpak's permission store, `kscreenlockerrc`, `ktrashrc` | firewall, per-app camera/microphone/location, screen lock, recent files, emptying the Trash |
| Notifications | `~/.config/huginn-shell/notifications.json` | Do Not Disturb, quiet hours, previews, per-app allow/banner/sound (the shell reads it in Phase 3) |
| Software Update | `huginn_updates.py` | see below |

Anything the system guards (firewall, time zone, other people's accounts) goes through polkit, so the system's own
window asks for the password; Settings never sees it. PowerDevil now starts with the session, so the power settings act.

**Software Update** (`apps/huginn_updates.py`): system packages through PackageKit (or `pkexec apt-get`), Flathub apps
(user and system), firmware through fwupd, and the Huginn browser straight from its repository. A newer browser goes
into `~/.local/share/huginn-os/browser/<commit>`; `/usr/bin/huginn` starts whichever copy is newer, and Go Back
returns to the previous one. Downloads are unpacked only inside their folder and must compile before they're used.
Automatic updates (on by default) run from the session every six hours: apps and Huginn at once, system updates
downloaded and installed at the next restart (PackageKit offline updates). The App Store has an Updates page.

**Online Accounts** (`apps/huginn_accounts.py`): Google and Microsoft through their own sign-in pages (the same OAuth
registration as Mail, `/etc/huginn/mail-oauth.json`), iCloud with an app-specific password, Nextcloud through its
login flow. Sign-ins are kept in the Passwords vault. Mail gets the account (it notices without a restart);
calendars come in over CalDAV (Microsoft: Graph) and edits made in Calendar go back, touching only the name, day and
time in the server's copy so invitees and alarms survive; contacts come down over CardDAV; Nextcloud files are
mounted with gvfs. `huginn_accounts.py watch` keeps them in step every 15 minutes.

**Photos editing** (`apps/huginn_photoedit.py`): Adjust (light, colour, detail, Auto Enhance), eleven filters with
live previews and strength, crop with shapes, straighten (trimmed so no empty corners), turn, flip, undo and redo,
hold to compare, Save as Copy. Non-destructive: the original is put aside at the first edit, edits are kept as
numbers, re-editing starts from the original, Revert to Original restores it.

**Easel** (`apps/huginn_easel.py`, `huginn_easel_ui.py`, `qml/Easel.qml`), the new image editor: pixel and vector
layers in one picture, like Affinity's single app. Pixel bench: seven brushes (size, hardness, flow, opacity,
scatter), eraser, fill (tolerance, touching only), gradients, rectangle/ellipse/lasso/magic-wand selections that add
and subtract, feather, grow and shrink, move (what's selected, or the layer), crop. Vector bench: rectangles,
ellipses, lines, stars, a pen with curves, text; pick, move, resize, rotate, arrange, align, and combine (unite,
subtract, intersect, exclude). Layers with blend modes, opacity, masks you paint on, adjustment layers, merge,
flatten, rasterise. Filters, canvas and image size, rotate and flip, trim. Files: `.easel` (zip of a manifest and
PNG layers), OpenRaster `.ora` for Krita and GIMP, PNG/JPEG/WebP/TIFF/SVG in; PNG, JPEG, WebP, SVG and PDF out (SVG
and PDF keep shapes as vectors). Round 1 of several: next are layer groups, free transform for pixels, clone and
healing brushes, curves, smart objects, guides and rulers, node editing, gradients on shapes, and PSD import.

Tested here: `settings_test` (61: every parser on real output formats, the right command for each change, passwd on a
pseudo-terminal, Huginn's own updater end to end), `settings_ui_test` (26: all 17 pages load clean, search),
`accounts_dav_test` (26, against a real CalDAV/CardDAV server, Radicale), `mail_absorb_test` (5), `photoedit_test`
(40), `easel_test` (89), `easel_ui_test` (20, real mouse and keys); the earlier suites still pass. Not tried here,
because this machine has none of it: real Wi‑Fi, Bluetooth, screens, sound, batteries, KWin's input devices,
AccountsService, PackageKit and fwupd, and signing in to the real Google, Microsoft and iCloud.

## Easel, Code and Clips: round two

The second round on the professional apps. Each change was tested against the real tools (debugpy, GDB, pylsp,
melt, ffmpeg's vid.stab), not mocks.

**Easel** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`)
- **Free transform** (Ctrl+T) of a layer or a selection: move, scale (Shift keeps the shape), rotate, flip.
- **Clone stamp** (S) and **healing brush** (J). Healing blends the patch's texture with what's around it. Alt-click a source, or let Easel pick a clean spot.
- **Curves** adjustment layers, per channel. The curve is a monotone cubic.
- **Gradient fills** on shapes: linear in any direction, or radial.
- **Point editing** (A) of vector outlines. Click a segment to add a point (a de Casteljau split), delete points, switch corner and smooth. Convert to Outlines turns type and simple shapes into paths.
- **PSD** in and out: layers, names, opacity, blend modes, hidden layers and the merged image (8-bit RGB and grey, raw and RLE).

**Code** (`apps/huginn_code.py`, new `apps/huginn_debug.py`)
- **A debugger** over the Debug Adapter Protocol, the protocol VS Code's debuggers speak:
  - Python uses debugpy. C, C++, Rust and Go use GDB 14+ (`gdb -i dap`). For compiled programs, Code asks for the program once and remembers it in `.huginn-debug`.
  - Click a line number or press F9 for a breakpoint. Breakpoints are kept per project and follow their code as lines are added or removed.
  - F5 starts or continues, F10/F11/Shift+F11 step, Shift+F5 stops. Run moves to Ctrl+F5.
  - The stopped line is marked. The Debug panel shows the call stack, variables a level at a time, and a console that works out expressions in the paused program. The controls dock in the panel, or float over the editor when the panel is closed.
- **Rename** (F2) across the project through the language server's `textDocument/rename`. It applies the WorkspaceEdit to open tabs (unsaved) and to closed files on disk. Without a server, whole words in the file are renamed.
- **Find all references** (Shift+F12) lists results in the Search panel. Without a server, they're found by name, in open tabs as typed and on disk for the rest.
- **Side by side** editing (Ctrl+\\).
- **A minimap** drawn by a Python image provider (`image://minimap`), with the visible part marked. Click or drag on it to scroll.

**Clips** (`apps/huginn_clips.py`)
- **Colour curves** per channel, through MLT's `avfilter.curves`. The curve pad draws the same natural cubic spline ffmpeg uses.
- **Steadying.** A quick `avfilter.deshake` plays at once. Meanwhile a careful two-pass vid.stab copy (detect, then transform with optimal zoom) is made in the background and swapped in for the viewer and the export.
  - Tested: on a shaky test clip, frame-to-frame difference falls by about half.
  - MLT's own `vidstab` filter wasn't used: its analysis only holds at the size it was made at, and Clips previews at a smaller size than it exports.
- **A mixer** with a strip per track: fader (track gain added to every clip's level), pan (MLT `panner`), mute, solo (the tracks' `hide` attributes) and meters from the sound outlines under the playhead. A fader drag is one undo step.
- **Captions** on their own track:
  - SRT and VTT in and out. Exports save an `.srt` alongside the video.
  - Speech to captions through whisper.cpp (`whisper-cli` and a ggml model) or faster-whisper when installed. The film's mix is rendered to 16 kHz mono first. Not shipped, because the models are large.

Packages added: `python3-debugpy`, `gdb`.

## Accessibility, three new apps, and the pro apps' round three

Tested against the real tools where this build machine has them: QEMU (a UEFI machine's screen drawn in the window),
SANE's test scanner, Tesseract, FluidSynth, git, pytest, `go test`, melt and ffmpeg.

**Settings → Accessibility** (`apps/qml/SetAccessibility.qml`)
- Seeing: the screen reader (Orca), Zoom (KWin's zoom effect: follow the pointer, keep it centred or push at the edges), bigger everything (the shell and apps scale by `QT_SCALE_FACTOR`), high contrast, solid surfaces instead of glass, reduce motion, colour filters (KWin's colour-blindness filters and greyscale) and pointer size.
- Hearing: a screen flash instead of the alert sound. Moving and typing: sticky, slow and bounce keys, mouse keys and the on-screen keyboard (Maliit).
- High contrast, solid surfaces and reduce motion are read by the shared theme, so every Huginn app follows them. KDE's own settings are written to `kaccessrc` and `kwinrc`, and KWin effects are switched over D-Bus so they take effect at once.

**Scan** (`apps/huginn_scan.py`, new): documents from scanners (SANE `scanimage`, glass or feeder, one side or both) or from photos of pages. A photo's paper is found (OpenCV, with a plain-numpy fallback) and straightened (`QTransform.quadToQuad`); drag the corners if the guess is off. Clean-up as Document (white paper, black ink, shadows gone), Grey, Colour or as it is; every page keeps its original. Tesseract reads the text; the PDF (A4, Letter or each page's size) gets a hidden layer of it, so it can be searched and copied.

**Machines** (`apps/huginn_machines.py`, new): other operating systems in a window on QEMU, with KVM when the computer allows. Machines recognises installers in Downloads (Ubuntu, Fedora, Debian, Mint, Windows…) and suggests memory, processors and disk. Windows machines get UEFI with Secure Boot (OVMF) and a TPM (swtpm). QEMU is controlled over QMP and drawn by Machines' own VNC (RFB 3.8) client over a private socket, so nothing listens on the network. Snapshots include the running state; closing Machines saves running machines to carry on later. A folder can be shared into Linux machines (9p).

**Tempo** (`apps/huginn_tempo.py`, `apps/huginn_tempo_engine.py`, new; first called Studio): a music studio in the GarageBand mould, with the depth of a DAW.
- Templates; instrument, drummer and audio tracks; regions to move, trim, split and copy; undo.
- Fifteen instruments: synthesised ones (FM, subtractive, organ, plucked) and General MIDI ones rendered from FluidSynth multisamples; three drum kits.
- A piano roll with velocity and quantize, a drum grid, a drummer (style, kit, a pad from simple to complex and soft to loud, fills) and 18 loops that follow the song's key.
- Smart controls; per-track EQ, compressor, drive, chorus, delay and filter; sends to a shared reverb (partitioned convolution) and echo; volume automation; a limiter on the output.
- Recording from the on-screen keyboard, the computer's keyboard, MIDI keyboards (`/dev/snd/midiC*D*`) and the microphone; cycle and metronome.
- Export to WAV, FLAC, MP3, AAC, Ogg, stems or MIDI; MIDI files and sounds come in by dropping them on the window.

**Easel**: *Fill with Surroundings* (content-aware fill: PatchMatch with expectation-maximisation over an image pyramid, on a crop round the selection, in the background), *text on a path* (type follows a pen path, with an offset along it), and *pen pressure* from tablets (size, strength, both or neither).

**Code**: *blame* by every line (`git blame --porcelain` on the unsaved text) and inline for the current line; *history* of the folder or the file with a lane graph of the branches, and each change's diff file by file; a *test explorer* for pytest (JUnit XML), Go (`go test -v`) and Rust (`cargo test`): run all, a file or one, with failures and their output.

**Clips**
- *Easing* between keyframes (even, ease in, ease out, both, hold). MLT animates in straight lines, so eased stretches are sampled every two frames.
- *Sound effects* per clip: clear voice (high-pass, presence, compressor), compressor, three-band EQ and echo. The EQ uses MLT's SoX filter: MLT's libavfilter biquads (`avfilter.bass`, `equalizer`, `highpass`) were found to pass sound through untouched.
- *Multicam*: two to four clips lined up by cross-correlating their sound; cut between angles with 1–4 or the angle tiles as it plays; pick whose sound to use; flatten back to clips.
- *Motion tracking*: draw a box round something and it's followed (OpenCV template matching, refreshed as it goes, searched for again when lost). Pixelate it (a run of MLT `obscure` filters), or make a title or picture follow it with position keyframes.

Packages added (`config/package-lists/51-huginn-settings.list`, `52-huginn-scan-machines-tempo.list`): `orca`, `speech-dispatcher`, `espeak-ng`, `maliit-keyboard`, `tesseract-ocr` and language packs, `python3-opencv`, `qemu-system-x86`, `qemu-utils`, `ovmf`, `swtpm`, `swtpm-tools`, `fluidsynth`, `fluid-soundfont-gm`.

Not tested here: KWin's effects and Orca (they need a KDE session), real scanners, KVM speed (this build machine has no KVM), sound output and the microphone (no sound card), drawing tablets, and whisper models.

## The pro suite

Four apps are being taken, round by round, to the level of the professional tools people already know:

| App | Measured against | Rounds so far |
|---|---|---|
| Easel | Photoshop, Illustrator | 4 |
| Code | Xcode, VS Code | 4 |
| Clips | Final Cut Pro, Premiere, DaVinci Resolve | 4 |
| Tempo (first called Studio) | Logic Pro, Ableton Live | 3 |

**Tempo, pro pass one** (`apps/huginn_tempo_engine.py`, `apps/huginn_tempo.py`, `apps/qml/Tempo.qml`)
- *Sections*: Intro, Verse, Chorus markers over the bars. Copy a section after itself, move it, or delete it with its music, and the song closes up; automation goes with it.
- *Track stacks*: buses with their own effects, fader and sends. Ctrl-click tracks to stack them, fold them away, or send any track into a stack. Solo and mute follow the stack.
- *Automation of any knob*: volume, pan, both sends and every effect's settings. Effects keep their state as knobs move, so sweeps don't click.
- *Sidechain*: any compressor can listen to another track (Duck Under… sets it up). The compressor now follows with real attack and release, a fast and a slow follower, whichever is higher.
- *Editing recordings*: gain, fades, reverse, transpose and follow-the-tempo. Stretching and transposing use our own phase vocoder, with phase locking so chords stay clear (a minute of stereo in about three seconds).
- *Takes and comping*: every pass round the cycle becomes a take, MIDI or sound (the count-in is no longer recorded). Comps are swiped across takes and crossfaded over 5 ms; flattening writes them as one recording.
- *Sampler*: any sound across the keys, its note heard by our own YIN pitch detector, held or one shot, with start, end, attack and release. Drum kits take sounds of your own on any drum.
- *MIDI effects*: an arpeggiator (up, down, up and down, as played, random; 1/8 to 1/32 and triplets; up to four octaves) and a chord trigger (fixed shapes, or the chords of the song's key, live too).
- Songs made in Studio move to Music/Tempo on first start.

**Tempo, pro pass two** (`apps/huginn_tempo_lv2.py`, new; `apps/huginn_tempo_engine.py`, `apps/huginn_tempo.py`, `apps/qml/Tempo.qml`)
- *Plugins*: the LV2 effects and instruments Linux's audio world shares, hosted through lilv. In the image: LSP's
  studio effects, Calf's (and its synth and organ), x42's, Dragonfly's reverbs, AVL's sampled drum kits and setBfree's
  tonewheel organ, about 240 effects and 8 instruments in all; anything else installed turns up too.
  - Found by a scan in a process of its own, as other studios do: each plugin is started and played a moment, and
    one that crashes, gives back no numbers (ZamEQ2: all NaN), or as an instrument makes no sound is left out
    without taking Tempo down. Also left out: meters and scopes (nothing to see without their own windows), plugins
    that need a file before they sound (samplers, impulse reverbs), and those whose sound engine brings in Qt or GTK
    (synthv1 and padthv1 load Qt there, which aborted the process). The list is kept until something is installed or
    removed.
  - The host gives what plugins ask for: URIDs, options (sample rate, block sizes), bounded blocks and a worker,
    whose jobs are done between blocks. Mono plugins run twice (left and right); extra inputs hear silence.
  - Effects go on any track, stack or the master like Tempo's own, with their first controls on the card and all
    of them, with the plugin's presets, in a panel (switches, named values, sliders on a log scale where the plugin
    says). Their knobs can be drawn over time. A plugin gone from the computer is passed through and says so.
  - Instruments are in the library under Plugins (kits open in the drum grid). A region is drawn in one pass as
    MIDI, after a moment of silence for kits to load their sounds, with the instrument's own tail; the keyboard's
    notes are kept per pitch and strength. Their first knobs are the Smart Controls.
  - lilv's Python side wants `liblilv-0.so` (only in the development package) and frees its objects in no order at
    exit (the process crashed on the way out): it's given the library itself, and its clean-ups are skipped at exit.
    Its scale points are read through the C calls (its wrapper frees them before they can be read). LV2's own
    descriptions of kinds of plugin are only in `lv2-dev` (1 MB), so that's in the image too.
  - Tested (10 checks): a plugin synth plays its region in stereo and a preset changes it; a sampled kit's first
    kick is heard; a reverb plugin adds a tail; drawing the x42 EQ's gain over time makes the second half 28.5 dB
    louder; a missing plugin passes the sound through; three plugins take 1.4 ms of a 21 ms block. On screen: the
    browser (search, kinds), adding Dragonfly Hall, the card and every control, a knob saved to the song, Calf
    Monosynth from the library with its knobs as Smart Controls and its 21 presets.

- *Tempo and time-signature changes* (`TempoMap`, `MeterMap` in the engine). A change jumps to its tempo or glides
  there evenly from the one before (a glide's time is a logarithm, so beats and seconds convert exactly both ways,
  to 1e-14). Everything follows: where regions start and each time a loop comes round, the notes inside a region
  over a glide, recordings (lengths, takes, comps, splits), automation, the clock and display (tempo and signature
  where the playhead is; changing the tempo there changes the change that governs it), the click and the count-in
  (each beat of the signature, quarters in 4/4, eighths in 6/8), and MIDI files in and out (a glide as steps an
  eighth apart: MIDI has none). Bars are counted in quarter notes, so 6/8 is three beats a bar (it was six); the
  ruler, the bar lines, sections, the drummer, loops and new regions go by the bars where they are.
  - The Tempo lane (Tempo in the toolbar): the tempo as a line along the song; double-click it to add a change,
    drag one along or up and down, pick one for its tempo, Glide or removing it. Signature changes show there as
    chips (double-click one to remove it); clicking the display's signature changes it from the playhead's bar on.
  - Fixed on the way: starting play inside a cycle went silent on every pass after the first until the playhead
    passed where it started, and the count-in's last block was a whole block long, putting the song's clock out by
    up to a block.
  - Tested (15 checks): a jump and a glide timed against working by hand, beats to seconds and back, bar lines
    across 4/4, 3/4 and 6/8, a note after a change and one inside a region over a glide starting where the map says,
    and MIDI keeping a jump, a glide and a signature change. On screen: the lane, adding a change, dragging it to
    117, Glide, a 3/4 bar from bar 6 with the ruler, the lane's chip and the display following.

- *Groove*: a region's swing (50 % straight to 75 %, 66 % for triplets, on eighths or sixteenths) and humanizing
  (timing and strength a little off, the same each time), as it plays: the notes stay where they were written
  (Region › Groove).
- *Controllers*: a lane under the piano roll for each note's strength (drag its bar) and for the sustain pedal,
  pitch bend (two semitones either way) and the mod wheel, drawn over the region. A plugin instrument gets them as
  MIDI (pitch bend every 10 ms along a drawn line); Tempo's own instruments hold notes while the pedal is down and
  bend and shake (vibrato, 5.5 Hz) each note by playing it faster and slower, as samplers do.
  - Tested (9 checks): swung eighths a third of an eighth late at 66.7 %, humanizing a little off and the same each
    time, the pedal holding a short note, a full bend taking Tempo's organ from 440 to 493.8 Hz and Calf's synth the
    same over MIDI, a drawn bend gliding, the mod wheel's vibrato. On screen: notes' strength bars and a drawn bend.
  - Not yet: controllers in MIDI files, and on the live keyboard.

**Tempo, pro pass three: sound for games** (`apps/huginn_tempo_game.py`, new; `apps/huginn_tempo.py`,
`apps/qml/Tempo.qml`). A studio making a game needs things from a music program that a songwriter never asks for.

- *Export for a Game* (Export › For a Game…). What: the whole song, each section, or each region of a track (voice
  lines, sound effects), and optionally a file per track (layers a game brings in and out). Files: WAV 16 or 24 bit,
  Ogg Vorbis or FLAC, at 48, 44.1 or 22.05 kHz, stereo or mono. Names an engine takes (`boss_fight_loop`, with a
  prefix; the same name twice is numbered). The sheet lists every file before anything is written, and exporting
  again replaces the files, since exporting again into the game's folder is the point.
  - *Loops that join.* The reverb and echo ringing after the last bar are laid under the first, so the file is
    exactly its bars long and plays round with no gap and no cut-off tail. Loop points are written into the file: a
    `smpl` chunk in a WAV (Godot, FMOD and Wwise read it), `LOOPSTART`/`LOOPLENGTH` tags in Ogg and FLAC.
    Each row can be set to loop or play once; sections called Intro, Outro, End or Sting start as "plays once" and
    keep their ringing.
  - *One level for every file*: to a loudness (−16 or −23 LUFS, measured as BS.1770 says) or to a peak, never
    above −1 dB true peak. Where the loudness asked for would clip, the file stops at the ceiling and the export
    says how many fell short: no limiter is run over your sound behind your back. Layers of one piece share the
    mix's gain, so played together they are still the mix.
  - A folder inside a Godot or Unreal project is recognised (project.godot, a .uproject): the sheet offers its sound
    folder and says what that engine does with a loop.
- *Sound effects from numbers* (Effect in the toolbar): coin, laser, explosion, power-up, hit, jump, blip, or a
  surprise; press a kind again for another, "A Little Different" to nudge one, or shape it with twenty sliders. It
  is sfxr's method and sfxr's numbers (one wave whose pitch slides, steps and wobbles, an envelope, two filters),
  drawn eight times finer than it is heard so sliding squares don't whistle. Add to the Song puts it on a Sound
  Effects track as an ordinary recording.
- *For recordings* (Region): **Strip Silence** cuts one long take into a region per stretch of sound (fifty voice
  lines read in one go become fifty regions, named and numbered; nothing is deleted, each can be dragged wider);
  **Normalize** sets a region's gain so it peaks 1 dB under full; **5 Variations** makes five slightly different
  copies after a sound (pitch, level), so a footstep heard a hundred times isn't one footstep.
- *Loudness as it plays*: the mixer's master strip shows short-term LUFS, the whole playing's LUFS and the peak, and
  says OVER if the mix went past full. Click it to start again.
- Fixed on the way: a one-channel file at any rate but 48 kHz came in 3 dB quieter than the same file at 48 kHz
  (ffmpeg's mono-to-stereo); and asking for the tempo line with an absurd number of points hung Tempo (found by the
  fuzz).

`tempo_game_test.py`: 81 checks, among them: a loop's join is no bigger a step than the wave's own; the loop points
read back from the WAV and from the Ogg's tags; files at the loudness asked for, and layers summing to the mix
within 0.05; three voice lines found in a take with room noise and a click; sfxr's "0.3" being 321 Hz, slides,
steps, both filters and a sweep; and the live meter agreeing with the offline measure to 0.3 LU. In the window:
the game sheet exporting into a made Godot folder with real clicks, the effect maker, and the meter moving.
Not checked: importing the files into a real Godot or Unreal editor (the loop chunk follows the WAV specification,
and what each engine does with it is from their documentation), and how the effects sound to an ear, since the build
machine has no sound card. Not in this pass: scoring to picture (a video track), an Ableton-style clip launcher, and
surround.

- *Freeze* and *Bounce in Place* (Smart Controls): freezing draws a track's instrument and effects once (their knobs
  as drawn) and plays it back from the file, light on the computer however heavy its plugins; its fader, pan and
  sends still work. Anything the sound depends on changing (its regions, instrument, effects, the song's key or
  timing) puts it out of date: it plays live again and offers to freeze again. Bouncing puts the same sound on an
  audio track of its own beside it, and mutes the original. Both in the background.
  - Tested (9 checks): frozen in 0.6 s, played from the file and the same as live to 0.00001, the fader moving
    it 12 dB, a new note making it out of date, a bounce beside the original with its sound, the original muted. On
    screen: freezing, the snowflake on the track.

- *Pitch correction* (Region › Pitch, on recordings): "Find the Notes" tracks the pitch every 10 ms (YIN on every
  frame at once, through FFTs) and splits it into notes, drawn as blobs over the line as sung. "Tune to the key"
  moves every note toward the nearest note of the song's key by as much as you like; a blob dragged to a pitch goes
  exactly there (double-click: back to following the key). Each note is shifted on its own (the phase vocoder, then
  played at the speed that keeps its length) and crossfaded in over 20 ms; between notes the recording is left as it
  was. Not yet: flattening drift and vibrato within a note, keeping a voice's formants on big moves.
  - Tested (7 checks) on a sung line of five notes off pitch (60.3, 62.4, 63.7, 65.1, 67.6, with vibrato): all five
    found, to a few cents and where they are, in 0.09 s for 4 s; at 100 % they come out at 60.00, 62.01, 64.00,
    65.00, 67.00, at 50 % half way; one dragged to B3 comes out at 59.00 and the rest as sung; between notes,
    untouched. On screen: finding them, the blobs on the key's lines at 100 %.

- *Mastering assistant* (beside the Mixer): it listens to the whole song and sets the master to it, in one of three
  characters (Clean, Warm with a soft tape-like curve, Punchy with a slower, firmer compressor) and for where it's
  going (streaming −14 LUFS, loud −9, podcast −16). Loudness is measured as streaming services do (ITU BS.1770:
  K-weighted, gated); four bands are moved toward a balanced mix's (at most 4 dB), a nearly mono mix opened a little
  and a very wide one narrowed, a glue compressor set just under the loud parts, the gain found by running the
  whole chain and putting it right, and a limiter looking 5 ms ahead keeps every peak under −1 dB. It can be
  switched off to hear the difference; a new character or loudness is worked out again from the same listening.
  - Tested (10 checks): a 1 kHz sine at −20 dBFS on both sides reads −20.00 LUFS and on one side −23.01, as the
    standard says; a dull mix at −23.9 LUFS comes out at −14.0 for streaming, −9.1 loud and −16.0 for a podcast,
    peaks never past −1.00 dB, its balance nearer the reference (21.1 dB off before, 13.5 after); 1.5 ms a block.
    On screen: mastering the test song, −18.2 → −14.3 LUFS, what it set.

**Clips, pro round four** (`apps/huginn_clips.py`, `apps/qml/Clips.qml`)
- *Speed ramps and held frames* (Speed). "Split Speed Here" gives the rest of a clip its own speed; split again
  for a stretch in between, then pick each stretch's speed (10 % to 8×). Changes glide (the speed moves in a
  straight line across up to 0.3 s of footage either side, so a ramp eases in and out) or step. "Hold This Frame"
  holds the picture under the playhead for two seconds (any length after). A bar under the clip shows the stretches:
  orange slower, blue faster, red held.
  - Ramps are drawn with MLT's `timeremap` link on a chain: Clips works out which second of footage each frame of
    the film shows (exactly, both ways: a glide's time is a logarithm) and gives MLT a point wherever the line bends
    and every frame of a glide. Ramps belong to the footage, so trimming, cutting, tracking and the waveform meters
    all go through the same mapping; a cut inside a held frame goes to where the hold starts.
  - A clip that grows past the room after it moves what follows on its track along, rather than refusing.
- *Green and blue screens* (a new Mask tab): Find It reads the screen's colour from the picture (the middle of the
  pixels where green or blue stands clear of the others), or pick it in the picture. How much is keyed, a soft
  edge, and taking away the screen's glow on the subject (FFmpeg's `chromakey` and `despill`). "Show the matte"
  shows the clip alone as white (stays) and black (goes), to judge the edge.
- *Shapes* (Mask): an oval, rectangle or diamond, soft-edged, the right way round or inside out, dragged and sized
  in the picture. Either the clip shows only inside it (what's under shows outside; with a key, both apply), or the
  Colour tab's grading only reaches inside it: a power window (`mask_start` / `mask_apply` round the grade). A shape
  can go with what motion tracking followed, keeping its distance from it.
- *Compound clips* (Compound in the toolbar, Alt+G): the picked clips become one, to move, trim, grade, key and
  mask as one. Open it (double-click, Return or Open) to edit inside, with the way back above the track names
  (Esc); it follows its insides' length, moving what's after it along when it grows. Break Apart puts its clips back
  where they came from, trimmed as it was. Built as a tractor of its own inside the project, on a see-through
  background so what's under it shows. Undo works inside and out; exporting from inside makes the whole film.
- *Find Shots* (toolbar): cuts a clip wherever its footage cuts to another shot: a frame whose colours and layout
  both jump, well above the usual change around it, so pans and busy shots don't count.
- *The beat* (Sound): marks the music's beat on the clip (spectral flux in bands with the low ones leading, the
  tempo from the strongest repeat between 70 and 180 a minute, the beats by dynamic programming, then nudged onto
  where the sound actually jumps). Taller marks on each bar; cuts, trims and moves snap to them, and they go where
  the clip goes.
- *Match another shot* (Colour): a clip's light and colour made to sit like another's: a 3D LUT that gives its
  lightness and two colour axes (CIE Lab) the other shot's average and spread (Reinhard's transfer), sampled over
  both clips, applied before any other grading.
- Fixed: exports were 16:15 pixels and pillarboxed (MLT's consumer, given a size and nothing else, assumed PAL's
  pixel shape): the export now says square pixels and the shape. The timeline's pictures now show the part of the
  footage a clip uses (trims, speed and ramps), not the whole file.
- Tested (85 checks, on made-up footage whose frames carry their own number): a stepped ramp 6 s long with every
  frame the footage it should be (±1 frame), four film frames per footage frame at 25 %, a held second, a glide
  that only moves forward with no jump in speed, cutting a ramped clip and the pictures unchanged; the screen's
  colour found (#1EC728 for #1EC828) and blue told apart, the background showing through and the subject kept,
  less green at the edge with spill taken away, the matte black and white; an oval, a rectangle inside out, a key
  and a shape together, a power window grey inside and coloured outside, a shape following a tracked thing 96 px
  in 1.5 s; a compound looking exactly like the clips it was made of, edited inside, growing and moving what
  follows, undone, trimmed and broken apart into the same pictures, see-through on top, graded as one; the two
  cuts of a three-shot clip and none in a busy pan, 120.2 and 95.2 beats a minute with every beat within 18 ms of
  the kick and none on the hats, in 0.1 s for 30 s; a warm shot matched to a cool one 97 % of the way on average;
  and a real export of all of it (640×360, square pixels, the right length, with sound). On screen: the key and the
  oval with its outline, dragging it, the matte, a ramp's stretches and slowing one, opening and leaving a compound
  clip, Find Shots, matching a shot, the beat on a music clip.

**Clips, pro round five** (`apps/huginn_clips.py`, `apps/qml/Clips.qml`): a fuzz run first, then five things an editor reaches for
- *Fuzzed* (`scripts/tests/clips_fuzz.py`): random editing (45 commands, wrong arguments included: tracks that don't exist, words for
  numbers, sizes of 40 and of none), with the project checked after every step: no clip without length, before the start, over
  another or on a missing track; every number a number; undo giving back exactly what was there and redo the change; the film built
  every 20 steps and played by `melt` every 140. Over 60,000 steps across some 40 sequences. What it found, now fixed:
  - A short clip sped up (or ramped, or cut inside a held frame) could be left a fraction of a frame long: invisible and unpickable. No
    clip is now left shorter than 0.08 s; the speed is held back, the cut not made, and Clips says why.
  - A compound clip emptied from inside stayed as a clip of no length. It keeps a sliver while open and goes when closed (undo brings it back).
  - A setting given the wrong kind of value could break the film's description (a name that was a number, a group of settings replaced by
    one value, a fader given words). Every setting now has a kind and a furthest value: a clip 40 times its size is more picture than MLT
    can hold (3 GB for one frame, here).
  - A compound that couldn't be made left the clip order and id counter changed with nothing to undo.
  - Not a leak: the viewer's memory follows the size of the film (about 7 MB a clip while it's loaded) and levels off; reloading the same
    film 40 times adds nothing.
- *Insert and overwrite* (library: click to pick, then `,` or `.`, or the buttons). Insert goes in at the playhead and everything after
  moves along on every unlocked track (clips under the playhead are cut, markers move too); overwrite replaces what was there on its
  track. With In and Out marked, it fills that stretch. Refused, with nothing changed, where the clip under the playhead can't be cut
  (inside a held frame).
- *Blend modes* per layer: Normal, Screen, Add, Lighten, Multiply, Darken, Overlay, Soft Light, Hard Light, Difference (the mode of the
  track's `frei0r.cairoblend`). Click the word under a layer's name to go through them.
- *Backwards* (Speed tab): MLT's `timewarp` at a negative speed, at any speed. Cutting, trimming, slipping and overwriting know the footage
  runs the other way. Not with ramps, held frames or tracking, which belong to the footage's own time; each says so.
- *J K L*: L plays, again goes 2, 4, 8 times as fast; J the same backwards; K stops; the other key slows a step first. Sound only at 1×.
- *A frame as a picture* (camera under the viewer, Ctrl+Shift+S): the film's full size, from the originals, into Pictures/Clips.
- *Missing footage*: a moved or renamed file shows as missing in the library and as a dark red card with its name in the film, which
  still plays and exports. Find Missing looks by name in the usual folders, plugged-in drives and beside the footage that's still there;
  a dropped file that has a missing one's name takes its place.
- Tested (`scripts/tests/clips_round5_test.py`, 120 checks, on footage whose brightness is its own second): each blend mode's arithmetic
  on two greys; backwards at 1× and 2×, trimmed, cut (the earlier piece keeps the later footage), slipped; insert (three pieces, the
  music cut and moved, a marker moved, one undo) and overwrite (the tail untouched, a marked stretch filled exactly, a frame from a
  clip's edge leaving no sliver); the saved frame's size and content; a missing file's card, found by name, not found, dropped back;
  J K L's speeds, direction and stopping at the start; and each limit the fuzz found. Earlier rounds' tests give what they gave before
  this round: 56 of 56, 23 of 23, 40 of 41 (a tolerance in an old check), and one that stops at a check written for an older undo. On screen: the missing tile and Find Missing, picking and
  overwriting, the 2× chip, the Screen layer. Not tested: sound while shuttling (no sound card here).

**Clips, pro round six** (`apps/huginn_clips.py`, `apps/qml/Clips.qml`): cutting by what's said, adjustment layers, one colour on its
own, smooth slow motion, chapters
- *Editing by what's said* (Words tab): whisper (whisper.cpp with `-ml 1`, or faster-whisper with word times) writes down a clip's footage
  word by word, with a prompt full of ums so it keeps them (it leaves them out otherwise). The words are kept with the file
  (`~/.cache/huginn/clips/heard`), so every clip of it can be cut by them. Picked words come out with Cut Words; Cut the Ums takes every um,
  uh and er. Each cut reaches halfway into the quiet either side, neighbouring words go as one cut, and the track closes up (the same
  blade-and-ripple as Cut Pauses, from the end, so earlier times hold).
- *Adjustment layers*: a clip with nothing of its own on a picture track (never V1 or the captions), over the shot under the playhead. The
  tracks under the highest layer are built as one tractor of their own, the layer's colour and effects go on that tractor over the
  layer's span, and the rest is stacked over it; lower layers are found again inside it, so layers stack. Solos and mutes are decided over
  the whole film before it's split.
- *One colour* (Colour tab): an HSL secondary baked into a 33³ `.cube` LUT (kept by what it does, so the same change is the same file) and
  put through `avfilter.lut3d` after the grade: the range's hue turned, its colour stronger or weaker, lighter or darker, with a soft
  edge and greys left alone.
- *Smooth slow motion* (Speed tab): ffmpeg's `minterpolate` (motion-compensated, both ways) makes 2, 4 or 8 times the pictures for the part
  used and half a second either side, in the background like steadying; the clip plays as it was until it's ready, and says when a trim
  has gone past what was made. From the steadied copy when there is one. Not with ramps or backwards (they belong to the footage's own
  time); footage with enough pictures already is left alone.
- *Chapters*: markers become the video's chapters (ffmpeg's metadata file, copied in without re-encoding, for .mp4, .mov, .m4a and
  .webm), and a "0:00 Start" list beside it for video sites; a marked part gets its own chapters from its start.
- Tested (`scripts/tests/clips_round6_test.py`, 85 checks): the word lists, cuts and whisper's commands; the LUT's arithmetic (red to
  green, blue and grey untouched); an adjustment layer greying what's under it but not a clip over it, a second layer over both, undo;
  the colour range on red and blue footage; listening (through a stand-in for whisper.cpp), the ums cut out to the hundredth of a second,
  a picked word, locked tracks and backwards clips refused; smooth slow motion going from each picture shown twice to a new one every
  frame, at the same moment of the footage, twice then four times the pictures, stale after a trim; an exported video's three chapters, named
  and timed, and the list beside it. In the window (`clips_round6_ui.py`, 15 checks): the Words tab, its ums button, the one-colour and
  smooth switches, an adjustment layer's tabs, the chapters line, no QML complaints. The fuzz has the new commands (1,500 steps, nothing
  found); round five's test still gives 120 of 120.

**Tempo, pro pass five** (`apps/huginn_tempo.py`, `apps/huginn_tempo_engine.py`, `apps/qml/Tempo.qml`): from a recording, its
drums as notes and its chords; mastering toward a song you like; a film to score
- *Drums to Notes* (region pane, on a recording): onsets from the rise in forty log-spaced bands; each onset's new sound (as power,
  so hits at the same moment add up) split between a kick, a snare and a hi-hat by non-negative least squares on their spectra,
  first guessed and then learnt from the recording's clearest hits (each only in its own range, so a kick's click isn't learnt as
  a hat); what each drum leaves in the others' parts on its own is measured and taken away before deciding what else was hit.
  The hits go on a drum track under the recording as notes, velocity from how hard. Where every kick comes with a hat, the hat
  can't be told from the kick's click, and stays part of it.
- *Find the Chords* (a recording, or a region of notes): twelve-note chroma beat by beat (60 Hz–1.2 kHz, peaks only, the low
  notes counting a little more), major and minor triads with their overtones (an E's fifth overtone is a G#), and the best path
  through them (a change must be worth more than staying; quiet beats count less). Drums and noise get no chord. Play the
  Chords puts them on a pad under the region.
- *A reference song* (Mastering): its loudness, balance and width; Master Like It moves the four bands 80 % of the way to its
  balance (at most 6 dB) and makes the song as loud as it. Hear It in Place of Your Song plays the reference where the song is,
  turned to the song's loudness as it plays (mastered or not), so the comparison is fair.
- *Scoring a film*: a film dropped on Tempo becomes the song's picture: small pictures (ten a second, four for a film over a
  quarter of an hour) are read once in the background and the Picture window shows the one at the playhead; its sound comes in on
  a track of its own; where in the film the song starts can be moved. Export › The Film, With the Music copies the picture as it
  is and puts the song under it (AAC), starting where it should.
- Fuzzed (`apps_fuzz.py`, 1,600 calls): a region could be made any length, and a MIDI region is drawn whole, so one stretched
  a thousand hours out asked for 10 GB while playing. Regions now go up to 2,000 beats; drum and chord tracks are no longer than
  the sound they came from. Track names now stay words.
- Tested (`scripts/tests/tempo_pass5_test.py`, 56 checks): a beat on Tempo's own studio kit, every one of its 40 hits found and
  none made up, each to within 6 ms, a hit at the very start; three kits at two tempos, hits from half as hard to full under a
  noise floor: 9 in 10 found, next to nothing made up; the chords of a progression of eight on an organ and an electric piano,
  every one where it changes, six of eight on a bright plucked synth (a minor chord can read as major), written notes, a passing
  note, silence; the reference's loudness and balance, a dull mix mastered nearer it than plain mastering gets, as loud as it;
  in Tempo, a drum track made from a recording with its 40 notes, the chords of notes and of a recording, a pad playing them,
  the reference heard sample for sample where the song is and as loud, mastered like it, undo; a film's length and sound, its
  picture for each second, moved, and exported with the song under it (the picture copied, 4 s). In the window
  (`tempo_pass5_ui.py`, 12 checks): the region pane's new buttons and chord chips, the Picture window following the playhead
  and hiding, the film export, the reference box, no QML complaints. Pass three's test still gives 81 of 81.

**Audit, first pass (static checks and the security surfaces)**. `scripts/lint.sh` runs all of it; `ruff.toml` holds
the Python rules and says, rule by rule, why each one left out was left out.
- *What was run*: ruff's bug and security rules (pyflakes, bugbear, bandit) over all 118 Python files (about
  115,000 lines); shellcheck over the 36 shell scripts; clippy over the compositor (18,600 lines of Rust); a search
  of every source file for hidden direction-changing characters.
- *What it found*: no undefined names, no injection, no unsafe unpacking. shellcheck: nothing at warning level.
  clippy: 22 style notes (15 of them "this if can be collapsed"), no correctness lints; left as they are. The
  Python findings were read one by one: the SQL built from strings uses only fixed column names with bound values,
  outside XML is refused if it carries a DOCTYPE or ENTITY, archives are unpacked with traversal blocked, the
  closures flagged in loops are all used inside the loop that makes them.
- *Read by hand*: the helpers that run as root (`/usr/libexec/huginn-*`) and their polkit actions, everything that
  listens on a socket (all on 127.0.0.1 or a 0600 Unix socket with a peer check), the password vault (scrypt,
  AES-GCM, `secrets`), every place a fixed /tmp path or a web address is used.
- *Fixed*: a restore point's name went into GRUB's menu with only quotes removed, so a name with a new line in it
  could add lines to the menu's script (it takes an administrator to make one; now it is one plain line,
  `plain_reason`). Feeds and podcasts fetched whatever address a feed named, `file://` included; now only http(s)
  (`web_only`). Six unused imports and 25 in the tests removed; invisible characters in Mail's source written as
  escapes.
- *Not done, and worth saying*: this is not a line-by-line reading of 135,000 lines. The QML (170 files) was not
  linted or reformatted: it is the densest code here (1,700 lines over 200 characters) and the part a reader will
  find hardest; reformatting it is a job to do app by app with each one checked on screen. No optimisation was made
  in this pass: nothing was profiled, so nothing was changed on a guess.

**Audit, second pass: every app opened for real** (`scripts/tests/apps_real_check.py`). The smoke test opens each
app in its demo; this opens all 53 the way a person first meets them, as an ordinary user with an empty home folder,
times each to its first picture and records everything it says. All 53 start and draw; once the disk is warm each
is up in under a second beyond the test's own wait. Each picture was looked at. What that turned up:
- *Translate* told people to run `pipx install argostranslate` when the image came without the translator (a build
  with no route to PyTorch's server leaves it out). It now has an Add the Translator button that fetches it into the
  person's own folder (`add_translator`: a venv, the processor-only PyTorch, Argos), with no password. The fetch
  itself can't be tried from the build machine; the steps are the build's own, and its failure paths are checked.
- *App Store*: if Flathub was known but its list of apps had never been fetched, the store said "No catalogue yet"
  for good. It now fetches the list, and the empty screen has a Try Again button.
- *System Monitor* asked the icon theme for other apps' icons and got nothing when no theme was in force; it now
  looks in hicolor itself. Its footer said "1 apps".
- *Counts that read wrongly at one* ("1 files", "1 matches", "1 events", "1 tracks", "1 notes"): Code, Tempo,
  Archives, Backup, Online Accounts and Files. Every count in the windows and the Python was searched for.
- *Disks* showed a virtual machine's drives as "0x1af4"; now "Virtual drive".
- Seen and left: the first app started after boot takes far longer than the rest on a cold disk (19 s here, on a
  slow virtual disk; the libraries are being read for the first time). Maps and Weather show nothing without the
  network, and say so.
This pass looks at each app's first screen. It does not click through each app's features: the fuzzers and the
round tests do that for Code, Easel and Clips only.

**Audit, third pass: every app's commands, called with anything** (`scripts/tests/apps_fuzz.py <kit> <app> [steps]
[seed]`). One fuzz for all 53 apps: it opens the app as an ordinary user in a throwaway home, lists every command the
window can call, and calls them hundreds of times with what the app is showing (names, paths, ids) mixed with awkward
values (nothing, "/", "..", a billion, "not a number", the wrong kind of thing). It reports commands that fail, take
over two seconds or never return (also when stuck inside Qt), stops an app that writes more than 400 MB, and keeps
canary files beside the home and beside the app's own folders to show a delete that reaches too far. It never runs as
root. Every app now comes through several seeds clean. What it found, all fixed:

- **Deletes that reached too far.** Machines removed the folder named by whatever id it was given, so an id of "/"
  or ".." would have emptied the home folder; the AI model list did the same. Both now act only on an entry from
  their own list. Mail's "remove account" used its id in a file pattern ("*" matched every account). Camera and
  Recorder would trash or rename any path handed to them: now only their own pictures and recordings.
- **Signals to the wrong processes.** System Monitor's End, Force, Pause and Resume passed numbers straight to the
  system, where 0 and below mean "this whole group" or "everything of yours". Only single real processes now; the
  same guard is on the AI helper and Dictation, which read a process number back from a file.
- **Backup in a folder of the home.** Choosing, say, Music as the place for backups left all of Music out of the
  backup. Now only earlier backups are left out. Going back opens only a backup from the list and only a place
  inside it (`backup_inside_test.py`, 7 checks).
- **Text off the screen as a browser option.** Lens handed what it read to the browser as an argument; text starting
  with a dash would have been taken as one of the browser's options. Leading dashes are dropped.
- **Sheets.** A cell place before A1 was stored and then stopped the sheet saving (the column's name never
  finished); a fill or copy to a billion rows ran the computer out of memory. Every command's cell places are now
  brought onto the grid, selections named backwards are turned round, odd sizes and export kinds are refused
  (`sheets_grid_test.py`, 13 checks).
- **Tempo and Clips.** A seek or bar range a trillion beats out asked for all the memory there is; one clip placed at
  "not a number" stopped the timeline drawing. Both apps now keep every number they are given finite and within a
  million. About 80 Tempo commands that assumed a song was open now check; a long name when renaming is reported.
- **Smaller ones.** Money: a picture picked as a bank statement is refused with a message, and an amount too long
  to be real is refused. Maps: a place with no position is ignored. Calendar: stepping past year 1 or 9998. Store:
  only apps it listed are installed or opened. Settings: screen sizes, rates, window rules and game ids are checked
  before use. Scan, Screenshot, Slides, Notes, Code and Easel: a page, item or document that isn't there.

**Sheets, quicker.** What looked like slow frozen panes was three things. Each cell carried about forty items, most
of them decorations it almost never shows (selection edges, the fill handle, a note's corner, filter arrows, data
bars, merged blocks): those are now made only by the cells that show them, which halves what a sheet builds (12,095
items to 5,941 for an empty one) and takes opening a sheet from 0.54 s to 0.19 s here. Scrolling near the end of the
grid, or typing in its last rows, started all four panes again (0.4 s each time): rows and columns are now added on
(under 0.05 s). And opening or switching a sheet started the panes twice. The fuzz itself was also at fault: it never
let Qt free what a window had thrown away, so items piled up until the app crawled; it does now.
`sheets_grid_test.py` has 18 checks.

**Code, round seven: for game developers** (Godot and Unreal are what the studio trying Huginn OS works in).

- **Languages.** GDScript (annotations, `$Node` and `%Unique` paths, triple-quoted strings), Godot's scene and resource
  files, Godot shaders, GLSL and HLSL (Unreal's `.usf`/`.ush` among them), `.uproject`/`.uplugin` as JSON, and `;`
  comments and section heads in `.ini` files. A `.h` is C until it shows otherwise: C++ words in it, or a `.cpp` of
  its name beside it or in Unreal's `Private/`. Snippets for Godot's callbacks and Unreal's macros (`uclass`, `uprop`,
  `ufunc`, `uelog`); new-file templates; the folders engines fill (`.godot`, `Intermediate`, `Binaries`,
  `DerivedDataCache`, `Saved`) are left out of the file list and the search.
- **Build tasks** (`apps/huginn_build.py`; the Build tab in the bottom panel, Ctrl+Shift+B). A project is read for what
  it can do: Godot (run, open in the editor, import, check scripts, export each preset), Unreal (build the editor and
  the game, refresh clangd's code suggestions, open, play, generate project files, package, clean), CMake, Cargo,
  Make (each target), Go, npm scripts, .NET, and your own in `.huginn-tasks.json`. The task you pick as the default is
  kept per project. Tasks run in their own session, so Stop ends the compiler's children too.
- **Errors you can click.** The output of gcc and clang, rustc, MSVC-style tools (Unreal's header tool, C#,
  TypeScript), CMake, Godot, Go and Python tracebacks is read for places in real files: a line that names one opens it
  there, F8 and Shift+F8 walk the errors, and the status bar shows the count. A path is tried against the project,
  the build folders and the directory make says it entered; a file that isn't there is not a place.
- **Tools, one step each.** Git LFS, C++ build tools, Godot 4 and Godot 4 (.NET) from Flathub, shader tools and
  what Unreal's Setup.sh expects of the system, each added from the Build tab (Ubuntu's packages through the password
  prompt, Flathub's into your own apps without one). Git LFS now ships in the image. A project that uses LFS without
  it, or Godot or Unreal without the engine, says so in its task list. Unreal Engine itself comes from Epic: Code
  finds it from `UE_ROOT`, Epic's own list of installs, the usual folders, or the folder you choose.
- **GDScript suggestions** come from the Godot editor, which answers on a port while the project is open in it
  (`huginn_lsp_tcp.py` carries the conversation; this computer only). Closed, Code says so instead of complaining.
- After CMake configures or Unreal's suggestions task runs, `compile_commands.json` is put beside the sources and
  clangd started again.

`code_round7_test.py`: 93 checks, among them real builds with CMake and a C compiler and with Cargo (the error lands
on its line; fixed, it builds), and Ubuntu's Godot 3 reporting a script error that lands on the script's line. Not
checked here: Godot 4 itself (Flathub can't run in the build container), Godot's editor answering GDScript
questions, and anything against a real Unreal Engine, which is far too large to fetch; those commands follow Epic's
and Godot's documentation. Debugging inside Godot or Unreal came in round ten.

**Code, round eight: what it takes from Visual Studio Code.** VS Code still ships for Linux (1.148, November 2026;
only 32-bit ARM Linux was deprecated), so this isn't a rescue: it is so a project made there opens here as it is,
and so Code has the features people miss. None of VS Code's code is used (it is TypeScript on Electron; Code is
Python and QML): these are its file formats, read, and its features, written again. **Its extensions do not run in
Code**: they are programs for VS Code's own extension host.

- **A project's `.vscode` folder** (`apps/huginn_vscode.py`). `tasks.json`: its tasks lead the Build tab, with their
  arguments, working folder, environment, `dependsOn`, Linux overrides, the default build task and `${file}`,
  `${workspaceFolder}` and the rest filled in when run; a task that asks for an `${input:…}`, or belongs to an
  extension, is listed with why it can't run. `launch.json`: Python (debugpy) and C, C++ and Rust (cppdbg, lldb and
  gdb configurations, all through GDB) start from F5 or by name, their `preLaunchTask` first. `settings.json`:
  indentation, format and trim on save, final newline, line endings, rulers, `files.exclude`, `files.associations`,
  per language too; an `.editorconfig` still lies over it. `*.code-snippets`. A `.code-workspace` file opens its
  first folder with its settings. JSON with comments and trailing commas is read as VS Code reads it.
- **Settings** (Ctrl+,). Code's own are kept in `~/.config/huginn/code-settings.json` under VS Code's names
  (`editor.tabSize`, `files.autoSave`…), so the same file means the same thing; the project's lie over yours, and the
  page says which a value comes from. The file can be edited by hand, comments and all.
- **Keyboard shortcuts** you choose: a page listing every command, click one and press its new keys (two-step
  chords too); Code's own shortcut gives way, and so does whatever had those keys. A VS Code keymap is one switch.
- **Brought from VS Code**: its colour themes (a theme's `.json`: editor and syntax colours), and from its folder in
  the home (VSCodium's too) your snippets, the settings Code has, and your key bindings.
- **In the editor**: folding (by indentation; arrows in the gutter, Fold All; text is never left hidden with nothing
  over it), Emmet in HTML and CSS (`ul>li.item$*3` and Tab; `m10-20`), peek at a definition (Alt+F12), inlay hints
  (gathered at the end of the line: this editor can't put words between yours), rulers, zen mode, a history of each
  file (a copy at every save for a month, to compare with and go back to), and save automatically.
- **Another computer over SSH** (`apps/huginn_remote.py`; "Remote: Open a Folder on Another Computer"). The other
  computer needs only an SSH server. Its folder is mounted here with sshfs, so files, search, Git and the language
  helpers work on it as they are; Run and the Build tab's tasks are sent over ssh and their errors come back as
  places in the files here. One connection is shared, so ssh asks for a password or passphrase once, in the terminal:
  Code never sees it. Not over SSH: debugging; and the language helpers run here, so they know this computer's
  installed libraries, not the other's.

`code_round8_test.py`: 142 checks. Shortcut changes, folding, peek, Emmet and zen mode were also driven with real key
presses in the window. The SSH part ran for real against an SSH server on the build machine itself (a throwaway key,
localhost only, removed afterwards): mount, read and write through it, build there with the error landing on its
line here, fix, build, disconnect; without such a server the test says so and skips that part. Not checked: a
password prompt in the terminal (the test used a key), another real machine, and a real VS Code installation's
folder (a made one stood in). Not taken then: extensions, multi-root workspaces, notebooks, dev containers,
attaching a debugger (round nine, next), and inlay hints between words.

**Code, round nine: the six things round eight left.** What each one is, and where it stops.

- **Attach to a running program** ("Debug: Attach to a Running Program…", `apps/huginn_debug.py`). A list of your own
  running programs, found by name, command or number; Python ones are joined with debugpy, anything else with GDB.
  Detaching leaves the program running. launch.json's attach entries work: pick a process, a process number, or a
  port a program's own debugpy listens on (`python3 -m debugpy --listen 5678 app.py`), with path mappings. If the
  kernel forbids attaching (Ubuntu's ptrace setting), Code says so and names the setting; it does not change it.
- **Debugging where the project runs** (over SSH, and in a container). The debugger itself (gdb, debugpy) is run on
  the other computer through the same ssh connection, or inside the container through the engine's exec, so the
  program, its libraries and its debugger are one machine's; only the conversation comes here, and file paths are
  translated both ways so breakpoints set in the files here stop there. The other side needs gdb 14+ or debugpy.
- **Dev containers** (`apps/huginn_container.py`; "Container: Open This Project in Its Container…"). Reads
  `.devcontainer/devcontainer.json` (image or Dockerfile build, workspace folder, user, environment, ports opened on
  this computer only, mounts, run arguments, the create and start commands) and runs it with Docker or Podman. The
  folder is shared in, so files are edited here as always; Run, Build, the debugger and "Open a Shell Inside" happen
  in the container. Before the first start a sheet lists, in words, everything the file will do on this computer
  (a privileged container is said loudly), because a project's devcontainer.json is someone else's instructions.
  Not done then, and said so: Dev Container Features, Docker Compose projects (both done in round thirteen, below).
  Neither engine is preinstalled.
- **Extensions** (`apps/huginn_extensions.py`; "Extensions…"). A VS Code extension is data (colour themes,
  snippets, file types, key bindings) and usually also a program for VS Code's own extension host. That program
  cannot run outside VS Code, so Code takes the data and says plainly what it left out; a package that is only a
  program is refused with that reason. From a .vsix, only package.json and the data files it names are unpacked:
  no program is written to disk and nothing in a package is run. Search and install from Open VSX (open-vsx.org,
  https only, that host only). Code's own extensions have the same shape and may add commands, which are lines for
  the terminal (`contributes.huginnCommands`), run only when picked, with `${file}` filled in as one shell word.
- **Notebooks** (`apps/huginn_notebook.py`, `apps/huginn_nb_kernel.py`, `apps/qml/NotebookView.qml`). An .ipynb
  opens as cells: Python with its output under it (text, errors, tables, pictures, matplotlib figures), and Markdown
  between. Shift+Enter runs a cell and moves on; Run All, Stop, Restart, Clear Outputs. The file stays Jupyter's
  format 4 with everything Code doesn't use kept, so Jupyter, VS Code and GitHub read what Code saved; "As JSON"
  shows the file's own text. Cells are run by a plain Python Code starts itself (the project's .venv when there is
  one): no Jupyter, no ipykernel. That is also the limit: IPython's `%magics` and `!shell` lines aren't Python and
  are declined in words, `input()` isn't answered, there are no widgets, and other languages' kernels aren't run.
- **Workspaces of several folders.** A .code-workspace file opens all its folders (before: the first only), and
  "Workspace: Add a Folder…" makes one by hand; "Save as a .code-workspace File…" writes VS Code's own file. The
  Files list has a heading per folder; quick open and search look in all of them. One folder is the working folder,
  marked with a dot: Git, Build, Run, the debugger, tasks and .vscode settings are its, and it follows the file you
  are in. That is the difference from VS Code, which shows every folder's Git at once.

`code_round9_test.py`: 157 checks. For real: attaching to a running Python program (by process and by port) and to
a compiled one, stopping at a breakpoint and leaving it running; debugging a Python and a C program on an SSH
server (the build machine's own, throwaway key, localhost) with breakpoints, variables and stepping; notebooks end
to end including a stopped cell and a crashed Python. With a stand-in: the container engine (a script named docker
that runs commands in a linked folder: build, run, exec, the debugger inside, stop, remove) and the Open VSX
registry (a local server). The new sheets, the notebook view and the workspace headings were also opened in the
real window with real key presses.

Then against the real things, where the build machine could reach them:
- **Real Podman** (`code_container_real_check.py`, 16 checks; Podman 5.7 with runc, an image made from Ubuntu's
  own packages since no registry can be reached from there). Code built the image from the project's Dockerfile
  with its build argument, started the container, ran the create and start commands in the shared folder, ran a
  Build inside (reading a file only the image has) with the error landing on its line here, debugged a Python file
  inside with a breakpoint, variables and a step, found the running container again on reopening, stopped,
  restarted without rebuilding, and removed it. Two faults only a real engine shows were fixed: Podman run by root
  was asked for a mode only rootless Podman has (`--userns=keep-id`), and when a build failed Code went on waiting
  with "starting…"; now the terminal's line leaves its result where Code reads it, and Code says at once that the
  container didn't start. Not checked: rootless Podman (the build machine forbids user namespaces, so the run was
  as root) and Docker.
- **Real extensions** (`code_extensions_real_check.py`, 28 checks): Night Owl, Atom One Dark Theme,
  JavaScript (ES6) code snippets and Dracula, from their makers' GitHub sources, packed as vsce packs a
  .vsix. Every theme that ships went on with a background, text and syntax colours and the right light-or-dark;
  the snippets arrived in JavaScript, TypeScript and the rest; only data files were unpacked. Dracula's sources hold
  no theme file (it is built at publishing), which showed that Code counted what a manifest names instead of what a
  package holds: it now counts what is there.
- **matplotlib in a notebook**: two figures left open by a cell come out as two PNGs under it, not blank, closed
  once shown, and kept in the file as Jupyter keeps them (4 checks, in `code_round9_test.py`).
- **Still not checked: the real open-vsx.org.** The build machine's network doesn't allow that host (nor any
  container registry), so searching and fetching have only met a local stand-in speaking Open VSX's documented
  answers. Also unchecked: a second real machine over SSH, and a remote debugger behind a password prompt.
Also fixed, found by the fuzz: completion asked for a line below zero raised an error.

**Code, round ten: debugging the game itself** (for the studio trying Huginn OS; `apps/huginn_debug.py`,
`apps/huginn_code.py`, `apps/qml/Code.qml`; `scripts/tests/code_round10_test.py`, 23 checks).
- **Godot 4, GDScript.** Godot's editor is itself a debug adapter (Editor Settings › Network › Debug Adapter, port
  6006) while the project is open in it. "Debug: The Game in Godot", "…the Scene Open in Godot's Editor" and "…This
  Scene in Godot" (and F5 in a .gd or .tscn file) ask it to play the main scene, the current one or a res:// scene,
  with Code's breakpoints; it stops there, and Code shows the call stack, locals and members, the game's printing,
  stepping and expressions as for any program. The editor closed, Code says to open it (Build › Open in the
  editor). Godot 3 can't be debugged from outside its editor, and says so.
- **Unreal, C++.** "Debug: Unreal Editor with This Project" and "Debug: The Game on Its Own (Unreal)" run
  `Engine/Binaries/Linux/UnrealEditor` with the .uproject (and `-game -log -windowed`) under GDB 14+, in the
  project's folder, with the engine's own SIGUSR1/SIGUSR2 passed on rather than stopping, and Epic's pretty printers
  (`Engine/Extras/GDBPrinters`) loaded when the engine has them, so FString, TArray and TMap show their contents.
- The game-debugging commands appear in the palette only in a Godot or Unreal project.
- Tested with a stand-in for Godot's editor that answers as Godot does (the request order Godot expects, launch
  refused for the wrong project, breakpoints by real path, a stop with a two-frame stack, locals and members, the
  game's output, carrying on to the end), and for Unreal with a small C program as UnrealEditor in a made-up engine
  folder: GDB really stops at the breakpoint in it, shows its variables, and runs it to the end with `-game` passed.
  Not tried: Godot 4's real editor and a real Unreal Engine (neither can run in the build container).

**Code in glass panels** (`apps/qml/Code.qml`, with `GlassWindow.qml` and `Seg.qml`; `scripts/tests/code_glass_ui.py`,
34 checks, with Reduce Transparency on as well). Code was the last big app still on opaque slabs, so it now wears the same glass as the rest:
- **A rail and a panel.** The tools that switched the side panel now stand in their own slim rail (tips beside them,
  badges for changes, problems and failed tests). Click the lit tool, or Ctrl+B, and the panel goes away while the rail
  stays; the code moves up beside it. Zen still hides everything but the code.
- **Glass, not slabs.** The panels, the top islands, the name island and the status pills are Code's own tinted glass,
  and the code sits on a deeper, see-through pane with the window's light coming through (the light is turned up a
  little for Code: `GlassWindow.glowBoost`). The current line is a faint wash of Code's colour. Reduce Transparency
  makes all of it solid again, and an imported VS Code theme keeps its own paper.
- **The status line as islands**: branch and changes, problems, remote, container and build at the left; where the
  cursor is (click: Go to Line), wrapping, and the language (click: Languages) at the right.
- **Run** is the island's one filled button (`Seg.primary`), so it's found at a glance.
- Under Huginn's own top bar, maximised, the top islands keep the bar's colour, beside the shell's.

**Code, round eleven: long files** (`apps/huginn_code.py`, `apps/qml/Code.qml`; `scripts/tests/code_round11_test.py`,
43 checks in the real window; `scripts/tests/code_big_check.py` for timings at any length). Before, much of what Code
did at each key went over the whole file, some of it more than once, and colouring a file did that once per line. On
the two-core test machine (before → after):
- 2,000 lines: open 0.9 → 0.25 s; a key 79 → 2 ms; Enter 128 → 4 ms; Undo 109 → 3 ms.
- 20,000 lines: open 59 → 0.9 s (all coloured at 1.6 s); a key 579 → 15 ms; the cursor down a line 91 → 2 ms;
  Enter 645 → 23 ms; Undo 666 → 17 ms.
- 100,000 lines (3.3 MB): before, the window was still frozen 16 minutes after opening it; now it shows in 5 s and is
  all coloured by 11 s; a key 53 ms, Enter 54 ms, Undo 55 ms.

What changed:
- *Code follows the editor's own document.* Each key used to send the whole text from the window to Code, which
  compared it, counted its lines and kept it; the colouring of every line did the same. Now Code hears what changed
  (where, and how much) and changes its copy by that much. Colouring isn't a change, so it no longer counts as one. A
  whole-text comparison is made only for a big paste or when the text is taken again. Checked with 400 random edits,
  Undo and Redo (emoji and no-break spaces among them): never out of step. Fixed on the way: a no-break space became an
  ordinary space at the first key typed in a file.
- *Places are asked of the document.* The window rebuilt a list of every line's start after each key and counted
  lines from the top whenever the cursor moved. Now a line and column, a line's start and end, and a line's place come
  from the document. The key handler, bracket pairs, snippets, Emmet, several cursors and Huginn AI's suggestions read
  the line they're on (or a few thousand characters round it), not the file.
- *Colouring.* Colouring a line makes Qt's layout go over every line after it, so a file was coloured in time that
  grew with the square of its length. Now the layout waits while a file is coloured, then lays the file out once. A
  file over 8,000 lines (or 400 KB) shows at once and is coloured a slice at a time from the top, pausing while you
  type. Its colours are the same as all at once (checked on all 12,000 lines of a test file, with edits made while it
  ran). Colouring itself is about a third faster: runs of plain characters are passed over in one step, and strings
  and JSON keys are found by pattern. A line over 10,000 characters is coloured only that far, as in VS Code.
- *Only what's in view*: the line numbers, Git's marks (when there are many), the fold arrows and blame are made for
  the rows in view, not for every line. Moving the cursor no longer stirs everything placed by line height (that's
  what made the cursor slow).
- *Worked out once*: each file's rules (its .editorconfig, settings and indentation) were worked out again,
  .editorconfig files read from disk included, several times per key. Now they're kept until a setting or a file on
  disk changes.
- *Beside the window, for a long file*: the outline (breadcrumbs, sticky lines) and the folds are worked out in
  another thread when typing pauses. Python's syntax check of a big file (when no language helper runs) happens in
  another process. Word suggestions come from the 3,000 lines either side of the cursor. Markdown's preview copies the
  text only while it's shown (every file's text was copied into a hidden preview at each key). Find in the file
  catches up when typing pauses.
- *Fixed on the way*: the minimap of a file over 6,000 lines showed its first 6,000 stretched over the whole. It now
  shows all of it, a line in every so many. Breadcrumbs and sticky lines stopped at a file's 500th function; they now
  go to its end.

What a long file still costs, and why. The editor is still Qt's text editor (the TextEdit the window is built on). It
lays out the whole file when the file opens: most of the 5 s at 100,000 lines, and 1 s at 20,000 without any
colouring. After each key it also moves every line below the cursor, at about 0.6 µs a line. That's 15 ms in the
middle of 20,000 lines and 50 to 60 ms near the top of 100,000. In the first seconds after a 100,000-line file opens,
the window can pause for up to a quarter of a second while a slice is coloured. Going further needs an editor that
lays out only the lines on screen, which would replace the TextEdit; that wasn't part of this round. Files over 8 MB
still open read-only, as before.

**Code, round twelve: Huginn AI across the project** (new `apps/huginn_code_ai.py`; `apps/huginn_code.py`,
`apps/qml/Code.qml`, `apps/huginn_ai.py`; `scripts/tests/code_round12_test.py`, 46 checks against a stand-in AI service
on localhost, the panel in the real window included). Huginn AI could already explain, fix or rewrite code in the file
you were in. Now it can be asked about the whole project, and change several files at once.
- *The panel*: the sparkle at the foot of the rail (shown when Huginn AI is on and allowed in Code; Ctrl+Alt+I, or
  "AI: Ask About the Project…" in the palette). A conversation, follow-ups and all; a new one with the button at the
  top. It knows the file you're in, where the cursor is, what's selected and the problems Code found there.
- *It looks first.* Looking is plain text, so it works with every model Huginn AI can use, on this computer or a
  service. The model replies with READ (a file, or some of its lines), FIND (text across the project's files) or
  LIST (a folder). Code answers with what those find (an open file's unsaved changes included), up to six rounds, and
  then it must answer. The panel lists what it looked at as it goes. A few words before the READ lines ("Let me
  look…", as models do) still count as looking.
- *What's sent, and what never is.* With the question go the project's files by name, the open file (all of it when
  it's short, else 160 lines round the cursor) and what's selected. Files that look like secrets are never read:
  .env, keys and certificates, .netrc, credentials and secrets files. The model can't read or change anything outside
  the project or in .git. Under each answer the panel says what went to which service ("Nothing left this
  computer" for a model running here). On this computer, everything fits its 16,000-token window.
- *Changes, a file at a time.* The model writes them as SEARCH/REPLACE blocks. Each file shows in a list with what
  it adds and removes; click one to see it in Code's diff view, then **Put In** or **Leave It** (or **Put All In**).
  Each change is placed in the file as it is when you put it in, so what you typed meanwhile stays. A block is placed
  where its lines are exactly, else with the spaces at line ends not counting, else with the indentation not counting
  (the new lines then take the file's indentation). One that can't be placed is said so, and shown, to copy from.
- *Put in, not saved.* Changes go into the file's tab (opened for it if needed) as unsaved changes, one step of
  that file's Undo. A new file is made on disk and opened. Deleting and renaming files is left to you; the model is
  told to say which.
- Stop ends an answer part-way; turning Huginn AI off (or off for Code) says where to turn it on, and sends nothing.
- The demo (`--demo`) has a scripted conversation, for screenshots: it reads two files and changes both.
- Checked against a stand-in service speaking OpenAI's streaming API, with scripted replies. Its first message holds
  the file names and the open file, and never what's in .env. READ, FIND and LIST come back right. Six changes are
  offered: two put in, one a new file, one that doesn't match (said so), and two refused (outside the project, and
  .git). A follow-up carries the conversation. A model that only looks is made to answer after six rounds. Stop,
  a new conversation and Huginn AI turned off all work as described. Not tried: a real model. How well it answers is
  the model's; the protocol and the placing are made to forgive the usual slips (code fences, a file name in bold,
  a blank line more or less, indentation off).

**Code, round thirteen: dev containers finished, and Git for every folder** (new `apps/huginn_features.py`;
`apps/huginn_container.py`, `apps/huginn_code.py`, `apps/qml/Code.qml`; python3-yaml added to
`48-huginn-code.list`; `scripts/tests/code_round13_test.py`, 51 checks, against a stand-in registry and a stand-in
engine, the window included). The two dev container things round nine left out, and a workspace's other folders.
- *Dev Container Features.* The `features` in devcontainer.json are fetched and installed into the image. A name like
  `ghcr.io/devcontainers/features/node:1` is fetched from its registry the way the official tools do it: an
  anonymous token when the registry asks for one, then the manifest, then the layer. The layer must match its
  sha256 digest, or nothing is unpacked. It is unpacked only if it's plain files and folders, all inside its own
  folder. Kept in ~/.cache/huginn/features by digest, so a second start asks only for the manifest. Also: a folder
  beside devcontainer.json (`./tool`, never outside .devcontainer) and a .tgz at an https address. Plain http only
  to this computer.
  - *Order:* what a Feature depends on (`dependsOn`, fetched even if not named), then `installsAfter`, with
    `overrideFeatureInstallOrder` first. The override outranks installsAfter, never dependsOn.
  - *Options* become variables as the spec says (`install-tools` → INSTALL_TOOLS), with defaults; a string alone is
    the version.
  - *The image:* Code writes a Dockerfile: FROM the project's image (or the one its Dockerfile builds), each
    Feature's install.sh run as root in order with its options and _REMOTE_USER and friends, its containerEnv set
    after it, then the image's own user again. A Feature's own create and start commands run before the project's.
  - *Asked first:* before the first start, the sheet names the Features and says their install scripts run inside
    the image. A Feature asking for more of the container (privileged, extra capabilities, a mount, its own start
    program) is asked about in the terminal, "Allow this? [y/N]": No starts nothing.
- *Docker Compose projects.* `dockerComposeFile` (one or several, relative to devcontainer.json), `service` (the one
  Code works in), `runServices`. Code adds an override file of its own (JSON, which Compose reads as YAML) giving the
  service Code's container name and labels, its environment, mounts, user, the keep-alive when overrideCommand asks.
  So exec, the debugger and "Open a Shell Inside" work as before. Stop stops every service; Stop and Remove is
  `compose down`.
  - The sheet reads the Compose files first and says, per service that will run: built from what or which image,
    ports (TO THE NETWORK said loudly, this computer only said plainly), files shared from outside the project
    (Docker's socket said loudly), privileged, the host's network.
  - With Features, the service is built by Compose under a name Code gives it, the Features go on that, and Compose
    runs the result.
  - Compose comes from the engine (`docker compose`, else docker-compose, `podman compose`, podman-compose). When
    there is none, Code says which package adds it (docker-compose-v2, podman-compose).
- *Started in the terminal.* A project with Features or Compose is started by `huginn_container.py up`, typed into
  Code's terminal like the plain start. So fetching, building and the question can all be seen and answered there.
  How it ended is written where Code waits for it, as before.
- *Git for every folder of a workspace.* The Changes panel lists the workspace's folders when there's more than one:
  each repository's branch and how many changes, or "not a repository". Click one to work in it (its branch,
  changes and history fill the panel). The Files list marks changed files in every folder's repository, and a file
  from another folder has its gutter marks.
- Checked:
  - A stand-in OCI registry on localhost: token challenge, manifests, blobs. Refused: a tampered blob, a tar with
    `../`. A cached second fetch, a local Feature, order with dependsOn, installsAfter and the override, options,
    the Dockerfile and its context.
  - `up` against a stand-in docker with compose: No and Yes to a privileged Feature; the build, run, and the
    Feature's command before the project's. Compose up with the override's contents, the asks, stop and start
    again, and Compose with Features (two builds).
  - A missing Compose file, and no Compose for the engine. Three folders, two of them repositories with different
    branches, in the backend and the real window.
  - Round nine's checks updated (its Features line, its Compose refusal).
  - Found on the way: Code.qml had a property named `top`, which every Item already has, so the window wouldn't load.
    Round twelve's window checks then reported "0 passed" as fine. Rounds twelve and thirteen (and the glass
    check) now count a window that never loads as a failure.
- Not tried: a real Docker or Podman, a real registry (ghcr.io), a real Compose project. Neither engine nor Compose
  is preinstalled. Not done: Features' `customizations` (VS Code's extensions), lockfiles, Compose profiles.

**Clips and Tempo in glass panels** (`apps/qml/Clips.qml`, `apps/qml/Tempo.qml`; the glass itself is now
`GlassWindow`'s, shared by Code, Clips and Tempo: `glass`, `glassLine`, `deepGlass`, `topGlass`;
`scripts/tests/glass_islands_ui.py`, 31 checks). A lighter pass than Code's, keeping the dense parts dense:
- **Glass panels.** Clips' library, mixer and inspector, and Tempo's bench, loops drawer and transport, are each app's
  own tinted glass; the name island and the top toolbar match. Clips' timeline and Tempo's arrangement sit on the
  deeper pane, with their lanes as they were. Clips' picture stays on black, so colour is still judged against nothing.
- **Tools as islands.** The row of tools that sat inside Clips' timeline is now four islands over it (Select, Blade,
  Slip · Ripple, Cut Here, Marker… · the tracks · Mixer and Captions), with the zoom in its own island at the right
  (it narrows rather than run into the tools in a small window; the length it repeated is already under the picture).
  Tempo's arrangement tools do the same: adding tracks and undo at the left; what to do with a picked region or
  section, and the zoom, at the right, following the arrangement's edge when the loops drawer opens. What was under
  the tools moved up into the room they left.
- Tempo's transport display no longer runs into the toolbar.

**Clips: three crashes, found by the app fuzz while checking the above** (`apps/huginn_clips.py`;
`scripts/tests/clips_reload_test.py`, 9 checks, which crashes on the old code). None came from the new look.
- *An edit while the film plays could crash Clips* (about one time in three: "Floating point exception"). Each edit
  builds the project again with a new MLT profile, and the sound, on a thread of its own, was still reading the old
  one after it was freed. The sound now stops before the swap and starts again on the new project, and keeps its own
  profile alive meanwhile.
- *A track asked for with a kind that isn't one* put a "<" into the XML's ids; MLT couldn't read it, and the next seek
  crashed. Only video and audio tracks are made now, and XML MLT can't read shows nothing instead of crashing.
- *A film named with a double quote* broke the XML the same way (the name is now quoted properly).
- The fuzz can now replay what a run printed: `FUZZ_SAY=1` prints each call, `FUZZ_REPLAY=<file>` calls them again
  in a fresh home, which is how these were pinned down.

**The app fuzz, all 53 apps, two new seeds** (11 and 12; `scripts/tests/fuzz_round3_test.py`, 12 checks, 10 of which
fail on the old code). The fuzz now also names the call that removed a canary (`CANARY gone after …`). Found and fixed:
- **Notes and Photos could move any folder to the Trash.** `trash()` took whatever path it was given; the fuzz moved
  the home's `.config` with it. Each now moves only what it shows: a note in its list, a picture in the library.
- **Writer crashed on learning an empty word** (inside Enchant, a segfault). Empty, spaced or overlong words never reach
  it now.
- **Mail stalled six seconds a call when no vault agent could start** (no runtime folder): every couple of seconds it
  started one and waited two seconds for its socket. Now an agent that can't be started isn't started, and Mail only
  tries again after a minute.
- A vault file that isn't JSON is now "damaged" (it was a raw JSON error, in Passwords, Authenticator and Mail).
- Archives said nothing useful on `open("")` (tarfile's own check raises), and Screenshot's crop raised on a frame of
  NaN or infinity: both now handled.
- Seeds 13 and 14: Code's multi-cursor edits that weren't `[start, end, text]` raised; now ignored.

**Tempo: the first note sounds at once** (`apps/huginn_tempo_engine.py`, `apps/huginn_tempo.py`;
`scripts/tests/tempo_live_note_test.py`, 10 checks). The first note of a General MIDI instrument (the default Grand
Piano, Strings, Guitar, Brass, Fingered Bass) made all of that instrument's notes with FluidSynth before it sounded:
two to seven seconds with the window frozen. Now a key pressed live (`live_note`) plays the instrument's stand-in
synth until its notes are ready (the piano's is the electric piano), they're made in the background, and a song's
instruments start being made as soon as it opens or a track's instrument changes. Playback and export still use the
real instrument, as before. Cached on disk as before, so this is a once-per-computer wait at most.

**Every app side by side** (all 53, dark and light): they now share one look, and none stands out the way Code did.
Small fixes from the comparison: the installer stays dark (light text over the night sky) even when asked for light,
which left its text unreadable; Code's demo project is each account's own (one shared /tmp folder stopped a second
account opening it); the demo data's weather, time zone and a contact's address use New York.

**The "grub>" prompt after installing** (seen on real hardware; `search --file` and `configfile` by hand started the
system, so the menu was fine and the pointer to it was not). GRUB finds its menu through a small pointer file that
names the system's disk by its id. A pointer naming an id that isn't there gives exactly that bare prompt: checked in
QEMU with Ubuntu's signed GRUB. Two changes. The installer now writes its own pointer, which looks for the disk by
id and then, if that finds nothing, by the menu file itself (the same test disk then starts). And, unless installing
to a USB drive, it looks at the other disks' EFI partitions: a pointer there that names a system which no longer
exists (an earlier Ubuntu or Huginn OS) is pointed at the new one, with the old file kept beside it; a pointer to a
system that is still there is left alone (`boot_pointer_test.py`, 13 checks).

**From the second run on real hardware (three screens, live session)**:
- *The start menu opened on the wrong screen.* Its window named no screen, so the compositor chose one, often a
  screen with no dock. It is now on the dock's screen, where it grows out of the orb (`shell/qml/Shell.qml`).
- *Left alone, the live session ended at the sign-in screen asking for a password* the trial account doesn't have.
  The live session no longer goes to sleep by itself (`huginn_sessiond.py`), and if its session ends for any reason
  the sign-in service signs straight back in (`Relogin=true`, set by `casper-bottom/99huginn_session`). What ended the session on
  that computer isn't known: sleep is the likeliest, a crash when the screens turned off is possible.
- *Run in Code did nothing the first time.* The command was typed into the terminal the moment its shell was
  started, and the shell throws away what arrives before its first prompt. `Shell.type_when_ready` holds it until
  the prompt is up. Reproduced and checked in the nested session.
- *Adding a language in Code failed in the live session.* The password prompt wouldn't take an empty password and
  the trial account has no other. In the live session nothing asks for one now (the polkit rule the installer
  removes), and the prompt accepts an empty password there. As an ordinary user and as root the install itself
  (PackageKit: refresh, then install) works in the test system.
- *The installer* now keeps GRUB's three-line pointer to its menu in both EFI/ubuntu and EFI/BOOT (`grub_pointers`).
  This is a precaution, not the known cause of the "grub>" prompt seen after one installation: tried in QEMU, the
  signed GRUB finds a pointer in either place.

**Code, pro round six: finding your way round** (`apps/huginn_code.py`, `apps/huginn_code_more.py`, `apps/qml/Code.qml`;
`scripts/tests/code_round6_test.py`, 49 checks):
- *Back and forward* (Alt+Left, Alt+Right): a jump of more than a few lines, or to another file, is remembered as a
  place (go to definition, a search result, a symbol, a click far away). Back returns through them, forward goes
  again; a file since deleted is stepped over.
- *The word under the cursor is highlighted* wherever else it is in view (or the selected word), so every use of a
  name shows at a glance. Off with more than one cursor; can be switched off in the command list.
- *Indent guides*: a faint line down each level of indentation, carried through empty lines. Follows the file's own
  indentation; can be switched off.
- *The cursor's place in each file is kept*: closing a file and opening it again, or opening the folder next week,
  puts the cursor back where it was (400 places a project).
- *Reopen Closed File* (Ctrl+Alt+W): the tab closed last comes back, then the one before, twenty deep.
- *.editorconfig*: a project's own rules are followed. Indentation (`indent_style`, `indent_size`, `tab_width`) sets
  what Tab, snippets, formatting and the guides use, and shows in the status bar; `trim_trailing_whitespace` and
  `insert_final_newline` decide the tidying on save in either direction, whatever Code's own setting; `end_of_line`
  is taken by new, empty files (a file that already has line endings keeps its own: Code doesn't rewrite a whole
  file's endings behind your back). Nearer files win, sections in order, looking stops at `root = true`; globs
  with `*`, `**`, `?`, `[…]`, `{a,b}` and `{1..9}`. Not used: `charset`, `max_line_length`.
- The fuzz gained these commands and four awkward `.editorconfig` files; three seeds of 1,500 steps, no problems.
  pytest joins the image (`48-huginn-code.list`): the Tests panel found no Python tests on a fresh install without it.
  Checked on screen in the nested session. One thing found there: the reopen key was first Ctrl+Alt+T, which is the
  desktop's own key for the Terminal.

**Code, pro round five** (`apps/huginn_code.py`, `apps/huginn_code_more.py`, `apps/qml/Code.qml`): a fuzz run first, then
three things an editor is expected to have.
- *What the fuzz found, fixed* (`scripts/tests/code_fuzz.py`: awkward files and about seventy random commands, with what's
  on disk checked after each save). Opening a pipe or a device hung Code for ever; Git output that wasn't UTF-8 crashed
  staging, branches and commits; Replace Everywhere crashed on a replacement naming a group the pattern lacks, and
  rewrote CRLF and Latin-1 files as LF and UTF-8; a file with mixed line endings was rewritten by opening and saving it
  untouched; Rename and Move to Trash took any path at all, not only ones inside the project; a link leading through a
  file broke the folder list; closing a folder crashed if a language server had failed to start; find-every-use and the
  signature hint froze for up to a minute on a 400 000-character line. UTF-16 files (as Windows writes them) used to
  open as "not text": they open and save as UTF-16 now.
- *Whole lines at a time*: Alt+Up/Down move the line or the selected lines, with Shift they copy; Ctrl+Shift+K
  deletes, Ctrl+J joins, Ctrl+L selects, Ctrl+Enter and Ctrl+Shift+Enter open a line below or above. Sort Lines, Remove
  Repeated Lines and Upper, Lower and Title Case are in the command list. Each is one replacement in the editor, so
  Undo takes it back.
- *Change marks that follow your typing*: the gutter's marks used to refresh only on save. They now compare the
  editor's text with the committed text a moment after each change (files up to 20 000 lines; longer ones keep the
  on-save marks). F7 and Shift+F7 go to the next and previous change; Put This Change Back undoes the one under the
  cursor.
- *Nothing unsaved is lost*: Code had no warning at all when its window closed with unsaved tabs. Unsaved text is now
  put by two seconds after each change (`~/.local/share/huginn/code-unsaved`, readable only by you) and brought back,
  still unsaved, the next time the file or its folder opens: after a quit, a crash or a power cut. If the file changed
  on disk meanwhile Code says so and asks before saving over it. Files over 4 MB aren't kept this way.
- Tests: `scripts/tests/code_round5_test.py` (93 checks). Checked on screen in the nested session: move, copy, delete
  and new line, the live marks, F7, put back, and work coming back after the app was killed. **The fuzz must not be run
  as root** (it now refuses): an early run of mine was, with a folder list that included `/`, and its Replace
  Everywhere reached files outside its own folder. Everything it touched was restored from the last push and the
  upstream sources and compared file by file.

**Code, pro round four** (`apps/huginn_code.py`, `apps/huginn_code_more.py`, new; `apps/qml/Code.qml`)
- *More than one cursor*: Ctrl+D adds the next match of the selection (or picks the word), Ctrl+Shift+L puts a
  cursor on every match, Alt+click adds one anywhere, Ctrl+Alt+Up/Down one on the line above or below. Typing,
  Backspace, Delete, Enter (keeping each line's indent), Tab, arrows, Home and End work at all of them; a word typed
  at all of them is one step of undo. Esc goes back to one.
- *Snippets*: about 70 across Python, JavaScript and TypeScript, C and C++, Rust, Go, shell, Markdown and HTML,
  offered in the completion list by name (`def`, `for`, `main`, `iferr`, `test`…). Tab goes from place to place;
  a name used twice in a snippet is written in both. The language server's own snippet completions work the same.
- *What the call wants*: typing `(` or `,` shows the function's parameters with the one being typed picked out
  (`textDocument/signatureHelp`; for Python without a server, from its `def` in an open file).
- *Quick fixes* (Ctrl+. or the light beside the line): the language server's code actions, and Code's own for
  Python's commonest problems: an unused import taken out (or just that name from a `from … import` list), a name
  never imported imported (standard modules, common names like `Path` or `dataclass`, the project's own modules)
  after the imports already there. All one step of undo.
- *Merge conflicts*: ours green, theirs blue, with "Keep ours", "Keep theirs" and "Keep both" over each (and for the
  whole file in the palette); diff3's base is understood. A tick in the Git panel marks a settled file resolved (it
  saves first, and won't while a conflict is left). A conflicted file's diff is against our side.
- *Sticky scroll*: the lines that open the class and function the top of the view is inside stay pinned there
  (click one to go to it). The *Outline* panel lists the file's classes, functions and headings, nested, with the
  one the cursor is in lit.
- *Markdown preview* (Ctrl+Shift+V): the file as it reads beside its text, scrolling with it.
- *When saving*: spaces at the ends of lines go and the file ends in one newline (Markdown's two-space line breaks
  kept); "Format When Saving" in the palette formats first with the language server (Python through autopep8, now
  in the image). Formatting and renaming now change open files undoably, in place, instead of reloading them.
- Fixed on the way: a translucent accent (`Qt.rgba(Theme.t.accent.r, …)`) came out black, because the theme's
  colours are strings, whose `.r` is undefined: selections in Code were nearly invisible, and 43 other tints
  across the apps and the shell were wrong. They use `Qt.alpha` now. A conflicted file was listed three times.
- Tested (34 checks) against a real pylsp and a real Git merge: snippet tab stops, mirrored names and indentation;
  pylsp's problems and its completions with the `def` snippet; three cursors typing and one undo taking all three
  back; the parameter being typed, from pylsp and by hand; taking out `import os` and adding
  `from pathlib import Path` after the imports; trimming a name from an import list; the sticky lines inside a
  method and leaving when it ends; the outline's extents; formatting on save through pylsp and autopep8; Markdown's
  line breaks kept; two conflicts read, theirs kept, both kept, undone, saved and marked resolved (Git says `M`);
  diff3. On screen: the light and its fix, nine cursors renaming `self` and one undo, the call's parameters, the
  `def` snippet tabbed through, the outline and sticky lines, a conflict settled and marked resolved, the Markdown
  preview.

**Easel, round thirteen: big pictures** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/huginn_easel_more.py`;
`scripts/tests/easel_round13_test.py`, 37 checks, every one against the long way to the last bit;
`scripts/tests/easel_big_check.py` for timings at 48 or 100 megapixels). The cost of anything you do now goes with
the screen, not with the picture. On a 48-megapixel, five-layer picture with an adjustment layer and a shadow, on a
two-core test machine (before → after): at 100%, the canvas drawn 2254 → 212 ms, a screenful's pan 4065 → ~250 ms, a
stroke's start and end 2514/2811 → 5/158 ms (2 ms a frame), an adjustment's slider 2254 → ~130 ms a step, Undo
2301 → 256 ms; fitted to the window, a change to one layer redrawn 3278 → 327 ms; Open 10.6 → 3.1 s; history 8 steps
in 3 GB → 35 in 2.2 GB. 100 megapixels with five layers works the same way in 3.8 GB.
- *The canvas puts together only the window it shows* (`Document.composite_view`, `Easel.render_view`): what's on
  screen and 30% more each side (so a short pan draws from what's there), at the size it shows (1/2, 1/4, 1/8 from the
  layers' small copies, cut to the window). Blends, masks, clipping, groups, adjustment layers and styles all go
  through it. The canvas (`EaselView`) tells Easel what it shows and asks again only when a pan or zoom leaves the
  window or crosses a sharpness step. `render()` still gives the whole picture (the older tests and the fuzzers).
  The last picture shown is kept until anything that shows changes (each layer's version, visibility, opacity,
  blend, mask, clipping, adjustment settings or styles).
- *Strokes draw into that window*: under and over the painted layer are put together for the window only (at its
  size), each frame redoes the patch the new dabs touched, the stroke starts from the picture already showing, and
  when it ends its frame is kept as the finished picture (checked equal). Merging a stroke works only on the box it
  touched. Move and Free Transform preview a window at a time too.
- *Small copies follow a stroke*: the shrink is now a block average (OpenCV's area resize on whole k×k blocks, the
  edges repeated), so a patch shrunk alone is exactly that patch of the whole; after a stroke the layer's 1/2, 1/4,
  1/8 copies are brought up to date where it was painted instead of being made again. Mask copies are kept by the
  mask's own picture, so painting a layer leaves them good.
- *Styles on a window, or on the small copy*: at full size a styled layer is styled on its window and as far round it
  as its styles reach (shadow distance and blur, glow, outline), then cut: exact, and a screen's worth instead of 48
  megapixels. Up to three windows are kept per layer, and a patch inside one is cut from it. Shown smaller than life,
  styles are drawn on the layer's small copy with their sizes at that scale (looks the same; within a pixel's shift
  at edges). Saving and exporting still style the whole layer.
- *History in tiles*: every step but the last keeps only the 256-pixel tiles that differ from the step after it
  (`Delta`; a picture just the same is kept as nothing), worked out in a background thread so nothing waits for it;
  Undo and Redo make the next step whole again as they go. History goes back up to 100 steps within a budget of a
  quarter of memory (1–4 GB), counted for real.
- *Opening and saving*: layers are unpacked side by side on every core (OpenCV's PNG reader, which lets other threads
  run; the same pixels as Qt's), the check that a file opened soundly puts together a window and the 1/8 copy instead
  of all of it, and the file's preview is made from the small copies. *Blur and Sharpen* go in bands on every core,
  each band with the rows the filter reaches round it (the same picture to the last bit).
- Also: ending a move no longer copies the whole layer one more time than it needs to.
- The canvas fuzz (`easel_view_fuzz.py`) now checks that the canvas's picture covers what shows and is exactly that
  window of the picture; 1500 steps, 270 checks, nothing wrong. Every older Easel test still passes.
- Not done: a graphics-card canvas. Measured, drawing the screen-size picture takes 2 to 5 ms a frame on the processor,
  so it isn't where the time went; and that path can't be tried on the build machine. Layers aren't paged to disk
  (see "Where Easel still falls short").

**Easel, round twelve: actions and batches, photos merged** (`apps/huginn_easel_ui.py`, `apps/huginn_easel_more.py`,
`apps/qml/Easel.qml`; `scripts/tests/easel_round12_test.py`, 30 checks, and `easel_round12_ui.py`, 11 in the window):
- **Actions** (Automate › Start Recording … Stop Recording…): what's done to the whole picture or the layer in front is
  kept as steps: filters, Image and Canvas Size, turns and flips, Trim, Flatten, select all/none/invert, Feather, Fill,
  Duplicate, Merge Down, adjustment layers and their settings (a slider's run is one step), a layer's opacity, blend
  and visibility. Strokes and other pointer work aren't (they belong to one picture). Image Size recorded in
  proportion plays in each picture's own proportion. Kept in `easel-actions.json`, read back made safe (unknown steps,
  odd arguments and nameless actions dropped). A red "Recording an action" badge shows while it records.
- **Actions › Play** runs one on the open picture, each step its own in History. **On a Folder…** runs it on every
  picture in a folder, one per turn of the event loop so the window stays alive (it waits behind a veil with the
  count), each result exported to "Edited by Easel" beside them in its own format; a file that can't be opened is
  named at the end and the rest go on; the picture that was open comes back.
- **Merge Photos** (Automate, also with no picture open; tick two or more in the folder): **Panorama** (OpenCV's
  stitcher; what no shot covered is clear), **Exposures** (exposure fusion, Mertens: shadows and highlights both
  kept, nothing to tune), **Focus stack** (each part from the photo where it's sharpest, near-ties blended so seams
  don't show). Brackets are lined up first (ECC, which doesn't mind one frame being darker or blurrier). The result is
  a new picture on one layer. Up to 24 photos of 60 megapixels each.

**Easel, round eleven: liquify, smooth tones, your own gradients, Colour Range**
(`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`; `scripts/tests/easel_round11_test.py`, 76 checks):
- *Liquify draws a patch at a time*, the last of the retouching tools to do so: under adjustment layers and blend
  modes on a 6-megapixel picture it now keeps up with the pen. Each frame is checked to be the true picture.
- *Gradients without steps.* A long gentle gradient in 8 bits has only so many levels to use, and drawn the plain way
  shows them as bands. Easel now works the gradient in fine numbers and rounds with an even grain
  (`ez.gradient_image`): averaged over a small patch the tone is right to a small part of a level everywhere, flat
  colour stays exactly itself, and the grain is the same every time. While dragging on a big picture the quick
  version is shown; what's kept on letting go is the fine one (a third of a second for 12 megapixels).
- *Adjustment layers one over another are worked as one* (`apply_adjust_run`): plain ones in a row (full strength,
  no mask, each channel on its own) carry fine numbers from one to the next and are rounded once. A stack of five
  costs what one did, and darken-then-lighten no longer loses tones twice.
- *Gradients of your own*: the gradient list has New from This…, which opens an editor (click the bar to add the
  front colour, drag markers, Remove, Turn Round; Opacity makes a colour see-through, Middle moves the place where
  it has half turned into the next). Kept in `easel-gradients.json` under the user's data; yours can
  be changed or forgotten, the ready-made ones can't be overwritten.
- *Select › Colour Range*: the front colour, highlights, midtones, shadows, or a family of hues, with a Range slider
  and what would be chosen washed over the picture as you move it (in pink, or, on a picture that is itself pink
  or red, whichever of green, blue and yellow shows best; the Quick Mask does the same). Soft where the picture is soft; inside the
  selection if there is one.
- Also: a selection of specks by the hundred thousand (a colour range over grain) is outlined by the patches the
  specks make up; an outline round every speck took many seconds. What's selected is unchanged.

**Easel, round ten: retouching speed, filter previews, Refine Edge, your own brushes, type spacing**
(`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`; `scripts/tests/easel_round10_test.py`, 43 checks):
- *Retouching brushes draw a patch at a time.* Dodge, burn, sponge, soften, sharpen, smudge, clone and heal used to
  put the whole picture together again for every movement of the pen whenever an adjustment layer, blend mode or
  clipping was in play. Now only the part under the brush is redrawn, as painting already did: on a 6-megapixel
  picture under an adjustment layer a frame takes a few hundredths of a second instead of most of one. Each frame is
  checked to be exactly the true picture.
- *Filters are tried on the canvas.* Open a filter and the picture shows it as the slider moves, inside the selection
  if there is one, with the sheet moved out of the way and nothing dimmed. Cancel puts it back; Apply is one step of
  undo and gives exactly what was shown. Starting anything else puts the preview away first.
- *Select › Refine Edge*: fits a rough selection's edge to the picture itself within a chosen reach (a guided
  filter, in a band along the edge only, so 3 megapixels take well under a second). Loose selections snap to the
  thing; fine strands come out partly selected instead of cut straight across.
- *Select › Make a Brush from It*: what's selected becomes a brush tip (dark marks, or a cut-out's shape), trimmed,
  brought down to 256 across, kept as a PNG under the user's data and there next time. It can be forgotten again.
- *Type*: Spacing (between letters) and Lines (between lines) on the text bar, kept in saved pictures.
- Also: the menu no longer runs under the panel on the right in a narrow window.

**Easel, round nine: brushes, gradients, selections** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`):
three of the gaps listed under round eight, narrowed.
- *Brush tips and dynamics.* A brush's mark can be a picture instead of a disc (bristle, grain, flat, spray, splatter,
  leaf: each made from numbers, the same every time), and can change as it goes: turn along the stroke, hold one
  angle like a nib, or have each dab turned, sized and faded by chance. Seven new brushes use them: Dry Bristle,
  Charcoal, Calligraphy Pen (thick across its nib, a hairline along it), Ribbon, Spray Can, Splatter, Leaves. The
  eraser uses them too. Still missing: tips from your own pictures, textures, tilt, wet mixing.
- *Gradients of several colours*: seven ready-made (Sunset, Sky, Fire, Chrome, Gold, Spectrum, Aurora) beside the two
  from the colours in hand, straight or round, with Reverse. Still missing: an editor for your own.
- *Quick Selection brush*: drag over a thing and the selection spreads to its edges, a little way from the brush at a
  time; Alt takes away. Spread sets how alike a colour must be.
- *Quick Mask* (Q): the selection becomes something you paint. The brush adds, the eraser takes away, any tip, soft
  or hard, shown as a wash of colour; Undo works on the mask; Q again and what's painted is the selection (a soft
  brush gives a soft edge). Any other command finishes it first.
- *Select › Smooth* (closes the pinholes and drops the specks the magic wand leaves) and *Select › Border* (a band
  along the edge).
- Still missing from selections: Select Subject, and Refine Edge for hair.
- Tests: `scripts/tests/easel_round9_test.py` (63 checks). On screen: a calligraphy stroke, the Quick Mask wash and the
  selection it leaves, the brush and gradient lists.

**Easel, round eight: toward the big editors** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`)
- *The canvas is put together at the size it's shown.* A big picture fitted to a window is shown at a half, a quarter
  or an eighth of its size, so that's the size it's now built at, from a smaller copy of each layer kept until that
  layer changes (pictures of 2 megapixels and up, at 50% zoom or less; zoom in and it's the full picture again;
  saving and exporting never use the copies). On the 4000 × 3000 test picture with an adjustment layer, a style and a
  clipped layer, fitted to a window: a change to one layer redraws in 33 ms where the whole picture took 330; dragging
  an adjustment's slider is 25 ms a step; a brush stroke 2 ms a frame, and 69 ms on letting go where it was 440.
  Moving and free-transforming a layer preview from small copies too.
- *Layer versions are never reused.* A layer's version was "the old one plus one", so undoing and then painting
  something different arrived at a number already used for another picture, and anything kept by version (a style's
  shadow, a thumbnail) could be stale. Versions now come from one counter, and a pixel layer comes back from Undo with
  the version it had, so what was kept for it is still good. The fuzz checks every kept copy against a fresh one.
- *Hue, Saturation, Colour and Luminosity blend modes*, the four Qt doesn't have, worked out by the W3C rules (checked
  pixel by pixel against a plain reference), in bands on every core, through every path the other modes take:
  painting live, groups, clipping, Merge Down. Kept in `.easel`, Photoshop and OpenRaster files.
- *Four more adjustment layers*: Exposure (stops, offset, gamma), Colour Balance (midtones, black and white left
  alone), Threshold, and Channel Mixer (greys stay grey). Exposure and Colour Balance use the 256-answer table.
- *Five more filters*: Clarity (midtone contrast without sharpening's halos), High Pass (for an Overlay layer),
  Reduce Noise (keeps edges), Soft Glow and Vignette.
- *A tone histogram*: behind the curve in Curves (what the curve is given) and above every other adjustment's sliders
  (what it makes of it), counted on a small copy and kept until the picture changes.
- Also from the canvas fuzz: Enter or Escape in the middle of dragging a transform handle raised an error.
- Tests: `scripts/tests/easel_round8_test.py` (72 checks). On screen: the histogram above an adjustment's slider and the
  longer blend list. **What this does not make Easel**: see "Where Easel still falls short" below.

**Where Easel still falls short of Photoshop and Affinity Photo** (so nobody is surprised; kept up to date, last after
round thirteen):
- *Colour depth and management*: 8 bits a channel, sRGB only. No 16- or 32-bit pictures, no ICC profiles, no CMYK, no
  soft proofing. This is the largest gap for print and for heavy tonal work, and it reaches into every pixel routine.
  (Round eleven takes the worst of the visible symptom away, steps in smooth tones, for gradients and for
  adjustment layers one over another; the pictures themselves are still 8-bit.)
- *How pictures are held*: each layer is still one whole picture in memory (round thirteen made everything else go
  with the screen: the canvas, strokes, styles, history in tiles). So what fits is what the computer's memory holds:
  100 megapixels with a handful of layers is smooth on a 7 GB, two-core machine; 100 megapixels with 50 layers
  (20 GB of pixels) needs that much memory, where the big editors page layers out to a scratch disk. The canvas is
  drawn by the processor, at screen size (2 to 5 ms a frame); filters and saving work on whole layers and take
  seconds on a big picture (in bands on every core, so faster on more of them), with the window waiting.
- *Selections*: no Select Subject or object selection (those need a trained model). Refine Edge and Colour Range
  have one control each, not Photoshop's whole workspaces.
- *Brushes*: no textures, dual brushes, tilt, wet mixing or brush files from other programs (.abr).
- *Type*: one style per text box. No paragraph controls (justify, indents, hyphenation), no OpenType features, and
  type doesn't stay editable in a Photoshop file.
- *Photography*: no raw files and no lens corrections. (Round twelve merges panoramas, exposures and focus stacks;
  exposures are fused, not made into a 32-bit HDR picture to tone-map.)
- *The rest*: actions can't record pointer work (strokes, a selection drawn) or pause for a choice; no artboards or
  slices, no 3D or video, no plug-ins, no generative fill, no channels panel, no pattern fills.

**Easel, the deep dives** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`): four more ways in, after round six's
command fuzz. Each has a script in `scripts/tests/` that runs as an ordinary user (they refuse root).
- *Damaged and hostile files* (`easel_files_fuzz.py`: Easel's own, OpenRaster, Photoshop and plain pictures, bytes
  flipped, cut short, manifests with values of the wrong kind, headers promising enormous pictures). **A Photoshop
  file whose header claimed 300 000 pixels a side made Easel ask for all of that memory and the system killed it.**
  Every reader now checks the size (and the size times the number of layers) before setting anything aside, and
  says the size in the refusal. Whatever else a file gets wrong, opening it gives a sound picture or a message: layer
  settings of the wrong kind go back to their usual value, pictures of the wrong size are fitted, shapes and styles
  that can't be drawn are dropped (a star with a billion points would never have finished drawing), and a pipe, a
  folder or a file over 2 GB is refused without being read. Place a Picture goes through the same door, and so can
  now place a Photoshop or Easel file. 4 500 damaged files: none crashed, hung or opened into nonsense.
- *What each format keeps* (`easel_formats_check.py`: one feature at a time, saved and opened again, compared pixel
  for pixel). Easel's own files, PNG, TIFF, WebP and BMP were already exact. **PDF and SVG ignored blend modes,
  adjustment layers and clipping** (a Multiply layer came out as Normal: off by up to 190 of 255); Photoshop and
  OpenRaster export dropped adjustment layers outright, OpenRaster lost clipping, and Photoshop got a group's blend
  mode wrong. All four now give the same picture: what the format can't say is merged, and only that (an adjustment
  with what's under it; in SVG and PDF everything up to the last layer that needs more than "this over that", with
  shapes above it still shapes), and the export message says when that happened.
- *A big picture* (`easel_speed_check.py`, 4000 × 3000). **Painting under an adjustment layer redrew the whole
  picture for every step of the brush: about a second a frame.** A stroke now puts together only the patch it
  touched, through blends, adjustments, masks, groups and clipping alike (1044 ms a frame to 11), and every frame is
  checked in the tests to be the true picture. Adjustments work in bands on every core, and the six that treat each
  channel alone use a table of 256 answers: same output to the last bit, 1.1 s to 0.37 s for Hue & Saturation here on
  two cores. **A ragged selection (the magic wand on a photograph) froze Easel for 13 seconds** joining its outline up;
  it's traced instead (0.04 s). Saving a 12-megapixel photo layer took 8 seconds of PNG packing: 0.8 now, for a file a
  sixth bigger, with layers packed side by side. A closed picture's memory wasn't given back (a transform or a
  stroke preview still pointed at it): 564 MB kept after closing became 311.
- *The canvas itself* (`easel_view_fuzz.py`: presses, drags, the wheel, keys and resizes on the item that draws the
  picture, drawn after each and compared with the picture Easel holds). The wheel could scroll the picture away
  into nowhere with only Fit to bring it back: a strip always stays in sight now. Enter in the middle of pulling a
  pen handle raised an error.
- *Selection outlines were of the wrong part*: the marching ants traced what was NOT selected, so they also ran round
  the canvas edge, and Select All showed none. Found by a test of the new outline code; it was there from the start.
- Tests: `scripts/tests/easel_round7_test.py` (93 checks). Checked on screen: a stroke under the demo picture's
  adjustment layer looks the same while painting as after, the magic wand's outline, and Select All's. Two checks in
  an older test now fail on purpose: with an adjustment layer on top, SVG and OpenRaster export one merged picture
  where they used to export layers that looked different from the picture.

**Easel, pro round six** (`apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`): a fuzz run first, then four
things a painter expects.
- *What the fuzz found, fixed* (`scripts/tests/easel_fuzz.py`: about 110 commands at random with sensible and senseless
  values; after one in a few it checks every layer, mask and the selection are the picture's size, that one command
  undone gives back the very same pixels, and that a picture saved and opened is the same). A second press with no
  release between, or Undo or a resize in the middle of a stroke, crashed Easel outright (the stroke's painter was
  still open on a picture being thrown away): a drag in progress is now finished or closed first. A resize or a canvas
  turn with a free transform open left a layer the old size: the transform is applied first. A pointer position that
  wasn't a number hung the brush for ever. Image Size and Canvas Size had no upper limit (New Picture's 16 384 a side
  now holds for both). Dropping a layer on its own group, moving a layer by nothing, ungrouping the only thing left,
  nudging with a guide at the corner, an export quality out of range and about a dozen settings handed nothing or
  not-a-number each raised an error; a layer's Visible could be set to a fraction.
- *Undo from the keyboard showed nothing* until the pointer crossed the picture (found checking this round on screen;
  it was there before). The canvas asked for a bare `update()`, which after a part-redraw (the brush outline following
  the pointer) left the rest as it was. It now always names the whole rectangle.
- *Clipping to the layer below* (Ctrl+Alt+G): the layer shows only where the one under it has something. Several layers
  can share one; an adjustment can be clipped; the pair takes the lower layer's opacity and blend. Kept in `.easel`
  files and read from and written to Photoshop files.
- *Lock Transparency*: brushes, Fill, gradients and Outline colour only what's already painted; the eraser paints
  the back colour.
- *A steadier brush*: the Steady slider makes the brush trail the pointer and evens out wobble; the stroke still ends
  where you let go.
- *Outline the selection* (Select › Outline…): a line of the front colour inside, outside or on the selection's edge.
- Tests: `scripts/tests/easel_round6_test.py` (65 checks); the three older Easel tests still pass (89, 34, 18). Checked on
  screen in the nested session: clipping by key and from the sheet, the layer list's marks, Steady in the bar. Not
  checked with a real pen tablet.

**Easel, pro round four** (`apps/huginn_easel_more.py`, new; `apps/huginn_easel.py`, `apps/huginn_easel_ui.py`, `apps/qml/Easel.qml`)
- *Layer styles* (the sparkle in Layers, or Layer › Layer Style): drop shadow (light angle, distance, softness,
  spread), outer glow, outline (outside, centre or inside, any width), inner shadow and colour overlay, on any
  layer or group, as you change them. Each is worked out from the layer's see-through edge (outlines from a true
  distance transform) and kept until the layer changes. The sheet sits beside the picture so the effect shows.
- *Layer groups* (Ctrl+G, Ctrl+Shift+G): folders in Layers that fold, nest, and have their own visibility,
  opacity, blend, mask and styles. A group is drawn on its own and then placed, so its opacity treats it as one
  picture and an adjustment inside it changes only the group. Layers step in and out of groups with the arrows or by
  dragging; the Move tool moves everything in one; duplicate, delete and Merge Down (into one layer) take the whole
  group. OpenRaster keeps groups as stacks; PSD gets their layers with the group's visibility and opacity (a group
  with styles goes as one picture, so it looks the same).
- *Smart objects* (Layer › Convert to Smart Object, or Place a Picture…): the original pixels are kept, so free
  transform (shrink, turn, grow back) is always drawn from them and loses nothing. Filters on a smart object become
  *smart filters*, listed under the layer: switch each off, change its strength or take it away.
- *Retouching brushes*: dodge and burn (shadows, midtones or highlights), sponge (takes colour out), soften and
  sharpen, each painting toward the effect with a soft edge and staying inside a selection; a smudge brush that
  carries wet paint along; and liquify: push, bloat, pucker, twirl and restore, warping a displacement field
  sampled smoothly from the original, so later strokes and Restore keep working from the unwarped picture.
- *Rulers and guides* (View, Ctrl+R): rulers along the picture's top and left; drag a guide out of one, move it
  with the Move tool, drag it off to remove it. *Snapping* (Ctrl+;): selections, shapes, crops and gradients snap
  to guides and to the canvas's edges and middle; moving a layer, a group, shapes or a transform snaps its nearest
  edge or middle. Guides are saved and follow canvas and image size changes.
- The tools rail goes to two columns when the window is too short for one.
- Tested (69 checks): every style against exact pixels (a 5 px outside outline exactly 5 px out, inner ones inside,
  shadow and glow where the light says, cached until the layer changes); groups' order, nesting, isolated opacity,
  hidden groups, adjustments inside, a group's outline round the group as a whole; .easel, OpenRaster and PSD round
  trips giving the same picture; a smart object shrunk to a tenth and back still pixel-sharp, its filter on, off and
  saved; dodge, burn, sponge, smudge and liquify (push, restore, bloat) moving the right pixels; and, through the
  app, grouping, stepping in and out of groups, dropping on a group, folding, moving and undoing a group,
  duplicating, deleting and merging one, one undo step for a dragged style slider, converting, transforming,
  filtering and rasterising a smart object, placing a picture, the brushes, guides (added, snapped to by a
  selection and a moved layer, dragged, dragged off, kept through a canvas change) and saving it all. On screen: a
  grouped badge with styles, the sun as a smart object with its filter, rulers, a guide pulled out of the ruler, the
  style sheet giving the group an orange outline, liquify pushing the card's edge.

## From power-on to the desktop

Every screen between pressing the power button and the desktop is now Huginn's own, and they flow into each other.

- **Live wallpapers** (`config/overlay/usr/share/huginn-os/live`): each realm has a scene of its own, painted on the
  graphics card and moving slowly. *Aurora*: northern lights folding over a range, stars, mist and a still lake.
  *Bifröst*: the bridge of light with sparks crossing it, over a sea of cloud. *Muspelheim*: a volcano and rivers of
  fire under smoke, embers rising. *Niflheim*: snowy ranges under a low winter sun, mist between them, snow falling.
  They are GLSL shaders (`shaders/live`, built by `scripts/make-live-wallpapers.py` with Qt's qsb into `.qsb` files),
  with a still of each for computers drawing without a graphics card, for Settings and for the boot screen. A scene
  never jumps: told to stop, it eases to rest. In the light appearance the same scenes are painted by day.
- **Boot screen** (Plymouth): the realm's scene, soft and dark, the mark, and a thin line of the realm's light that
  fills as the computer starts. An encrypted disk asks for its password in a glass pill where the line was. Shutting
  down shows the mark alone; updates say so, with how far along.
- **Sign-in screen** (Huginn's own: `shell/huginn_greeter.py`, `shell/qml/GreeterView.qml`): the live wallpaper moves
  behind a greeting and the time. You sign in in the dock: your picture, your name and your password sit where your
  apps will be, other people are beside them (click one, or Left and Right with the field empty), then sleep, restart
  and shut down. A quiet bar along the top has the date and time, the battery when there is one, and the session when
  there's a choice ("Desktop" or "Game Mode"; click it to change). A wrong password shakes the field and says so; after five, the service makes that name
  wait (30 seconds, doubling to ten minutes) and the wait counts down. Other screens show the wallpaper alone.
- **The wake**: when the password is right it becomes a line of light, the dock clears to your picture, places for
  your apps light up from the middle outwards, and the time blooms in the realm's colours and is gone. Then the
  sign-in screen leaves and your session starts on the screen it left.
- **Arrival** (`shell/qml/Arrival.qml`): the desktop starts with that last picture where it was (the dock, lit, your
  picture in the middle) over the same scene, then it fades and the bar, the real dock and the widgets come in.
- **On the desktop** the wallpaper is the same scene at rest. Settings › Appearance shows each realm's scene, keeps
  it moving on the desktop too if you like ("Live wallpaper"; never with Reduce motion), and dresses the sign-in
  screen in your realm ("Use Bifröst"), through Huginn's password prompt (`/usr/libexec/huginn-login-look`, polkit
  action `org.huginn.login-look`, writes `/etc/huginn/signin.conf.d/10-look.conf`).
- **Password prompts** (`apps/huginn_polkit.py`): Huginn's own polkit agent, a glass card.

Tested: the scenes and stills rendered with Mesa's OpenGL (llvmpipe) on a virtual display; the boot screen run by
Plymouth itself with its X11 renderer (starting, a disk password, shutting down); the shell's arrival and the
Appearance page; the sign-in screen as below.
Not tested here: how smooth the scenes are on real graphics cards (they are light: a few hundred operations a pixel).

### The lock screen

Locking (Super+L, the lid, going to sleep, the screen-off timer) shows the sign-in screen's own design
(`shell/huginn_locker.py` as the "Host" of `GreeterView.qml`, through `Locker.qml`): your realm behind the time, you
alone in the dock, Sleep and nothing else (Restart and Shut Down would close what you have open), and your sign-in
widgets under the same rule (a private one says "Private while locked"). Five wrong passwords make you wait, as at the
sign-in screen. When it's right the wake plays and the lock leaves with 0, which is what unlocks; a lock screen that
crashes is started again and never unlocks. Tested: `scripts/tests/locker_test.py` (14 checks) and under the real
compositor in a window. (`config/overlay/usr/share/huginn-os/lock/Lock.qml`, the earlier design, is now only the QML
preview session's.)

### Widgets on the sign-in screen

None to begin with: the sign-in screen is the time and the dock. Settings › Sign-In Screen (`apps/qml/SetSignIn.qml`)
adds them, up to six: **Today** (the next events in Calendar and Reminders), **Weather** (the first place in Weather),
**This PC** (Huginn OS's own updates, downloads that finished in the last day, the battery) and **Now Playing** (what
last played). Each is small, wide (two across) or tall (two down), packed in two columns at the right while the time
moves to the left; the page shows the sign-in screen as it will look, and dragging a widget onto another's place
changes the order. The sign-in screen itself offers no way to change them.

Each widget has **Before sign-in**. On: it shows what the desktop last saw (anyone at the computer can read it). Off:
its name and a lock, and none of its data ever leaves the person's own folder. Today and Now Playing start off.

How the data gets there without the sign-in screen (or root) reading anyone's files (`apps/huginn_signin_widgets.py`):
- Settings writes the choice to `~/.config/huginn/signin-widgets.json`.
- The desktop (`SignInSnapshot` in `shell/huginn_shell.py`) writes, every minute, the data of the widgets allowed
  before sign-in and only theirs to `~/.cache/huginn/signin-snapshot.json` (mode 600); with none allowed, no file.
- The sign-in service reads both in a process that has become that person first (`read_as`: no root reads in
  anyone's home, no links followed, regular files of at most 256 KB), keeps for each widget only the fields its tile
  draws, as short text, and gives private ones nothing but their name. This PC's update line is the system's own
  (`/var/lib/huginn-os-update`), read by the service.
- The greeter (`shell/qml/GreeterTile.qml`) draws what it is given, and works out what's past: Today drops events
  that are over, Weather says "As of …" after three hours and gives up after a day.

Tested: `signin_test.py` (the layout and snapshot rules, what a private widget may carry, the service handing them
over and carrying on past someone's broken files), `signin_real_check.py` as root (read as the person; a link from
the snapshot to /etc/shadow reads nothing; a file the person can't read stays unread; an oversized layout is no
widgets), `greeter_test.py` (four widgets on screen, two private, none of their data in any text on screen), the
Settings page through its own controls (adding, sizes, before sign-in, dragging to reorder, rubbish input), and the
desktop's snapshot (only allowed widgets, mode 600, gone when none are allowed).
Not tested here: on a started computer, which needs a restart after the update so the sign-in service reads them.

### Widgets from apps

Apps can put a widget of their own on the sign-in screen (and the lock screen), as Code (**Last Build**: passed or
failed, the project and task, when) and Tempo (**Current Song**: the song last worked on) do. No code of the app's
ever runs there: an app declares the widget and writes what it says, and the sign-in screen draws those words in one
of its own two templates, after checking and shortening every piece (`apps/huginn_signin_widgets.py`).

1. Declare it, installed with the app: `/usr/share/huginn/signin-widgets/<id>.json`, or for one person
   `~/.local/share/huginn/signin-widgets/<id>.json` (which can't take an id the system already has):

       {"id": "com.example.raid", "name": "Raid Night", "app": "Example Studio", "about": "Who's in tonight",
        "template": "list", "sizes": ["small", "wide"], "size": "wide", "before": false, "accent": "#E8505B"}

   `template` is `status` (a big line, a small one, an optional state, good or bad, shown as a green or red dot, and
   when) or `list` (up to four lines of two parts). `before` is whether it may show before sign-in when someone adds
   it; leave it false for anything personal.
2. Say what it says, whenever it changes: write `~/.cache/huginn/signin-widgets/<id>.json` (only yours to read), or
   use `huginn-signin-widget set <id> --big "Build passed" --small "huginn-os · Build" --state good`, or from
   Python `huginn_signin_widgets.publish("<id>", big=…, small=…, state=…, rows=[[…, …]], at=…)`.

It then appears in Settings › Sign-In Screen › Add a widget as "Example Studio · Raid Night". Added, it's in the
person's layout as `app:<id>` with its name, template and colour kept beside it, so the sign-in service needs nothing
of the app's to draw it; the desktop copies what it says into the snapshot each minute if it may show before sign-in,
and if not, the sign-in screen gets its name and a lock, as for Huginn's own. An app that's been removed leaves its
widget saying nothing new until it's taken off.

Tested: `signin_test.py` (declarations: odd ids, names, templates and colours; where they're found and in what order;
what a layout keeps and what saving takes from the declaration; publishing: only yours, cut short, nothing unknown
kept, oversized files ignored; the private one carries its name alone; the command; Code's and Tempo's own),
`greeter_test.py` (Code's widget on the screen with its words and when, nothing else of the file's).

### The sign-in screen's options

Also in Settings › Sign-In Screen. Each person's own, kept beside their widgets in `signin-widgets.json`
(`greet`, `clock`, `wake`) and used while they're the one chosen in the dock, and on their lock screen:
- **Greet me by name**: "Good morning, Astrid" rather than "Good morning". Off to begin with, since anyone at the
  computer reads it.
- **The time**: in the middle or at the left when there are no widgets (with widgets it's always at the left).
- **Play the wake when I sign in**: off, the sign-in screen simply fades to the wallpaper and the desktop's pieces
  come in without the dock carrying over. Reduce Motion on in Accessibility does the same (the service reads it from
  `~/.config/huginn-shell/settings.json`, as the person).

For everyone (`[Look]` in `/etc/huginn/signin.conf.d/10-look.conf`, written by `huginn-login-look` as an
administrator, like the realm):
- **The wallpaper** (`Realm=`): `own` (the default) wears whoever is picked in the dock's own wallpaper: their
  desktop's realm in their appearance, or their own picture (a made live wallpaper's picture, or its realm; a video
  one stays on the realm). It changes as someone else is picked, on every screen, so signing in carries straight on
  into the same picture on the desktop. The service reads each person's settings as them (`read_as`) and copies
  their picture, still as them, to `/run/huginn-signin/walls/<uid>.img` (root and the greeter's group only, 48 MB
  at most, never through a link); the greeter takes a picture from that folder and nowhere else. The lock screen
  wears your own the same way. A realm instead (`aurora`, …) is the same for everyone and nothing of anyone's is
  copied.
- **Who the dock shows** (`People=`): everyone; only whoever signed in last, with a Someone else button for anyone
  else to type their name; or no one, and everyone types a name. A list that isn't shown isn't sent to the sign-in
  screen either, nor is the last name when no one is shown.
- **Light by day** (`LightByDay=`): between sunrise and sunset (`huginn_sun.is_day`: the time zone's own city; 7:00 to
  19:00 where that can't be told) the sign-in screen and the lock screen wear their light look, the realm's day sky
  with dark ink on frosted white.

The desktop carries on from what the sign-in screen did: the greeter tells the service how it ended (`dock`,
`dock-light` or `plain`), the service puts it in the session as `HUGINN_ARRIVAL`, and the shell's arrival
(`shell/qml/Arrival.qml`) matches it.

Tested: `signin_test.py` (the options' rules, the look's keys, who is and isn't sent for each choice, the arrival
reaching the session and nothing else), `greeter_test.py` (greeted by name or not, the time at the left, the light
and dark looks, Someone else and back, no one shown), `signin_real_check.py` as root (the options and Reduce Motion
read as the person), `huginn-login-look` against a throwaway folder in dash and bash.

### The sign-in service

SDDM is not in the image. What stands between the computer starting and somebody's desktop is Huginn's own
(`apps/huginn_signind.py`, root, from `huginn-signin.service`):

- It shows the sign-in screen as the `huginn-greeter` account (made by `sysusers.d/huginn-signin.conf`; no shell, no
  password, groups `video` and `render` only): `/usr/libexec/huginn-greeter-session` runs Huginn's compositor on the
  screens with nobody's session in it and the greeter on top.
- The greeter can do nothing by itself. It sends a name and a password down `/run/huginn-signin/greeter.sock` (the
  greeter account's alone, mode 600, and the service checks who is on the other end) and is told yes or no. It may
  also ask who can sign in, and for sleep, restart or shut down (only while nobody is signed in).
- Each sign-in is done by a worker process of its own: PAM (`/etc/pam.d/huginn-signin`: the same modules Ubuntu's
  SDDM file names) runs there, so a module that crashes takes a worker down, not the service. On a right password the
  worker opens the session at once on a spare terminal (the kernel's `VT_OPENQRY`; logind hears of it from
  `pam_systemd`: seat0, that VT, class `user`, type `wayland`), becomes the person (groups, gid, uid, checked
  afterwards) and starts `/usr/bin/huginn-session` through their login shell, behind the sign-in screen while its
  wake plays (the hand-over, below). The session's own
  messages go to `~/.local/share/huginn/session.log` (the one before: `session.log.1`), which problem reports read.
  When the session ends the worker closes the PAM session and the sign-in screen comes back.
- Root, service accounts and accounts with no shell are refused before PAM is asked, as slowly as a wrong password.
- Signing in by itself: `[Autologin] User= Session= Relogin=` in `/etc/huginn/signin.conf.d/*.conf` (the installer
  and Settings › Users write `20-autologin.conf`; the installation drive writes `05-live.conf` with `Relogin=true`).
  It uses a PAM file of its own that asks for nothing. A by-itself session that ends at once isn't tried again.
- If the sign-in screen stops four times in quick succession the service gives up, and after three failed starts
  in a minute `huginn-signin-fallback.service` takes over: SDDM where it is still installed (a system installed
  before this and updated since), else a text sign-in on the first screen.

**The hand-over.** The desktop is started behind the sign-in screen and shown only once it's ready, so there's no
black screen between them:

1. Right password: the person's service manager (`user@UID.service`) is started, the session opens on its own
   terminal (above) and its compositor starts there unseen; the greeter plays its wake (its top bar fades, the dock
   stays) and says `leaving`, keeping its last picture.
2. Unseen, the compositor leaves the graphics card alone (the sign-in screen holds it): each screen's output exists
   from the start, so the shell lays itself out, and apps are told their frames are done twenty times a second, so
   they draw in full. The shell writes `$XDG_RUNTIME_DIR/huginn/shell-ready` once every screen's wallpaper and the
   arrival have drawn a frame (six seconds at most); the worker tells the service.
3. With the wake played and the desktop ready (or eight seconds gone), the service says `go`: the worker brings that
   terminal to the front (`VT_ACTIVATE`) and logind gives the session the graphics card. The compositor sets its
   screens up for drawing then, without resetting the card first, and its idle time (the screen lock) starts.
4. The sign-in screen isn't ended yet. Its last picture stays on the screen until the session's compositor has put
   its first frame over it (it writes `$XDG_RUNTIME_DIR/huginn/drawn`; fifteen seconds at most), then it is.
5. The shell's arrival waits until its terminal is the one in front (`XDG_VTNR` against
   `/sys/class/tty/tty0/active`), so it plays where it can be seen, carrying on from the sign-in screen's last
   picture.
6. **The same picture on both sides** (2026-11-30, asked for in testing: "almost seamless as the animation
   finishes"). As its wake ends, the greeter keeps its last picture of each screen (`QQuickWindow.grabWindow`) in
   `/run/huginn-signin/frame/last-<screen>.png` (the service makes the folder, the greeter's, readable by anyone;
   cleared when the sign-in screen comes back). The session's compositor shows that picture over everything on the
   screen of that name and size, so its first frame is the sign-in screen's last, pixel for pixel, holds it 260 ms
   and fades it over 640 ms (`arrival_frame` in `compositor/src/render.rs`; counted from the first frame shown). The
   desktop's pieces come in under the fade: the shell sees the picture (`HUGINN_ARRIVAL_OVERLAY`, set by Huginn's
   compositor only) and arrives "plain" instead of drawing its own copy of the sign-in screen's dock. Without the
   picture (KWin, a screen of another size, an old file), the arrival is as before.

If the desktop isn't ready after eight seconds it is shown anyway, with the sign-in screen's wallpaper as a still
under everything for its first twenty seconds (`HUGINN_SPLASH`, `/usr/share/huginn-os/live/arrive/<realm>.png`;
`compositor/src/render.rs`). A session that ends before it's shown brings a fresh sign-in screen. Signing in by
itself, and a computer with no spare terminal, start on VT 1 after the greeter has gone, as before.

How it is switched on is made of plain files, so an update can put it in place and Go Back can take it away exactly:
`graphical.target.d/huginn-signin.conf` (Wants the service) and `sddm.service.d/huginn-signin.conf` (SDDM starts only
when the fallback's flag exists). On a system updated from SDDM, who signs in by itself and the sign-in screen's
realm are carried over (`config/hooks/47-sign-in.sh`), and SDDM's settings and Huginn theme are still shipped for
that fallback alone; they go once the new sign-in has been seen working on real computers.

Tested: the service's logic with stand-in workers (`scripts/tests/signin_test.py`: sign-in, the wait
after wrong tries, odd and hostile requests, a stranger on the socket, workers dying, a greeter that won't leave or
keeps dying, signing in by itself, Relogin, the hand-over's order and its time limits); the workers against real PAM and real accounts as root in a throwaway
system (`signin_real_check.py`, 38 checks: wrong and unknown names, root and shell-less accounts, becoming the
person with their groups, home, environment and nothing of the service's left open, the log, stop, the greeter's
account); the screen against the real service (`greeter_test.py`, with pictures), and under the real
compositor in a window, typed into through the compositor's keyboard, through to the greeter leaving with 0; the
update from an SDDM image and its exact undo on a clean copy of the built image.
Seen working in a virtual machine (QEMU, no 3D, an installed test system updated through Settings' way of
staging): the update at boot, the sign-in screen, the session starting unseen on tty2, the wake, the hand-over
in order (the sign-in screen's last picture stays up across the terminal switch until the desktop's first frame),
the arrival and the desktop settling, and the text consoles still reachable. That machine draws
everything in software and is far slower than a real computer (the shell takes minutes to load), so its time
limits were stretched on the test disk to watch the order, and with the real limits it falls back as described
above. Not seen: how smooth it looks on a real graphics card, more than one screen, and the fallback service.

## Install Huginn OS: our own installer

`apps/huginn_installer.py` + `apps/qml/Installer.qml` (the app, as the live user) and `apps/huginn_install_engine.py`
(the engine, as root). Started from the installation drive, the installer opens by itself; closing it leaves you
trying Huginn OS, and it waits in the launcher.

- **The dock path** (2026-11-28, direction A of the installer mockups): the installer fills the screen with the night
  sky. Its own top bar shows what it is, the network, the power, and help seeing, hearing and typing; each step sits in
  a glass card; the steps are islands in a dock that keep their answers (any can be clicked; going forward stops at a
  step with something missing), the one you're on raised and lit; the orb at the end is the last look, then Install.
  Always dark (glass over the aurora), teal.
  - New steps: **Ready?** (power from `/sys/class/power_supply`, room, the internet, Secure Boot from its EFI variable,
    Windows' Fast Startup from the hibernation file's mark, BitLocker; graphics from `/sys/bus/pci`, Wi‑Fi, Bluetooth,
    sound, a camera, memory; Wi‑Fi joined here); **Extras** (media formats downloaded from Ubuntu, built on the
    computer, or not now; Microsoft's fonts with their licence; fonts for every script; NVIDIA's driver when there's an
    NVIDIA card; printer drivers); **Apps** (what ships, game-development tools, Flathub, and the Linux versions of
    apps found in Windows); **From Windows** (only when Windows stays: whose things, which folders with their counts,
    copied or used where they are); **Safety** (encryption moved here, with an eight-word recovery key added as a
    second LUKS key slot; restore points before updates, the firewall, security fixes by themselves). Help seeing and
    typing (the screen reader, everything bigger, stronger contrast, less motion, the on-screen keyboard) works in the
    installer at once and stays on for the person installed.
  - `--probe-windows PART` (the engine, as root): Windows mounted read-only (ntfs3, else ntfs-3g) somewhere of its own,
    its people and folders counted (for 12 s at most), apps found in Program Files, AppData and the Start menu,
    unmounted.
  - **After the first start** (`apps/huginn_first_start.py`, `huginn-first-start.service`): the engine writes what
    needs the internet or time to `/var/lib/huginn/first-start.json`; the service, after the network, adds the
    packages, NVIDIA's driver (`ubuntu-drivers`), apps from Flathub, builds FFmpeg with every format into `/usr/local`
    (x264, x265, fdk-aac, libvpx, Opus, dav1d, LAME…), and copies the person's things from Windows (nothing
    overwritten) or mounts Windows read-only at each start with a Windows folder in their home. Offline it exits 75 and
    systemd tries again in ten minutes; each task is done once; one that fails three times is left and said in
    `first-start.status.json`.
  - Tested (`scripts/tests/installer_dock_test.py`, 54 checks): plans with the new parts and the ones refused (a
    made-up recovery key, Windows on the disk being erased); what the first start is given; a made-up C: drive
    surveyed (its people, not Public or Default; folders counted; four apps; Fast Startup on and off); the first
    start's order, its dry run, copying without overwriting, mounting read-only once, waiting while offline, giving
    up on a broken task after three tries; and the window: ten islands and the orb, answers kept, From Windows
    there only when Windows stays, every new step's choices, the plan they make, the last look and the
    installation's steps to the end, with no QML complaints.
  - **Bookmarks from Windows**: From Windows counts the bookmarks in each person's Edge, Chrome, Brave, Vivaldi, Opera
    and Firefox (Chromium's Bookmarks files, Firefox's places.sqlite opened read-only and immutable) and offers
    "Bookmarks into Huginn". The first start adds them to Huginn's Favorites (its browser-data.json, after any there,
    none twice); with Huginn already open it leaves "Bookmarks from Windows.html" in the home to import instead.
    Saved passwords and Wi‑Fi keys stay in Windows.
  - **The chip and a PIN** (Safety, with encryption, on computers with a TPM 2.0): the disk opens with a short PIN
    on the boot screen instead of the password. initramfs-tools can't ask a TPM, so the installed system switches to
    dracut: `dracut`, `systemd-cryptsetup` and `tpm2-tools` (dracut's TPM part needs it) ride on the ISO in
    `pool/tpm` (fetched by the build, installed offline). In two steps, so nothing is swapped until the chip has
    taken the PIN: systemd-cryptsetup and the TPM's tools first, beside initramfs-tools; then
    `systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=7 --tpm2-with-pin=yes` seals the PIN to the chip with Secure
    Boot's state (the password and PIN go in its environment, never on a command line or in the log); only then
    dracut, crypttab's `tpm2-device=auto`, and a host-only dracut configuration. The password and recovery key keep working; with no chip, no packages, or the chip refusing,
    it's the password alone and initramfs-tools stays. Tested (`scripts/tests/installer_gaps_test.py`, 29 checks)
    against made-up browsers and a fake chip; not yet on a real TPM.
- **Steps** (before the dock path), in a rail at the left that can be gone back along: Welcome (language, then Try or Install), Keyboard
  (search, and a place to try it; picked from the language, applied to the live session at once), Network (Wi‑Fi
  through NetworkManager; optional), Disk, You (name → user name and computer name suggested, password with its
  strength, sign in by myself), Time zone (picked from the language), Ready (everything once more; the button says
  "Erase and Install" when it will). Continue stays put, saying why, until a step is complete.
- **Time zones** come from tzdata's `zone.tab` with their country (Qt's names) and what the zone is called there
  ("Central"), each with its time now and UTC offset. The language's country's zones come first ("Suggested for
  United States": the seven people mean, not zone.tab's 29), then them all; a search matches every word against the
  city, country, zone name, abbreviations (CST, CET) and offset (`utc-6`), and Enter takes the first. The list is a
  model filtered in Python (`ZoneModel`): QML had filtered a copy of all 418 zones at every key, which took about
  0.9 s per key here (much longer on a slow computer), and was the installer "hanging". Each part of the installer
  also says when it changes (language, layout, zone, you, …) instead of one signal for everything, so picking a
  zone or typing a name no longer makes every list look again. The default zone is the language's (the live
  system's clock is in UTC).
- **Disks** are read without root (lsblk and /sys): the live drive itself is never offered; Windows, Linux, macOS,
  EFI and recovery partitions are recognised; free space is found from the partition table. A bar shows the disk as
  it will be. **Erase**: GPT, a 512 MB EFI partition and the rest (BIOS computers get a 1 MiB BIOS boot partition).
  **Beside**: new partitions in the free space, sharing the disk's EFI partition with Windows (Windows' files left
  alone, its fallback boot file too), and GRUB's menu offers both. **Your own partitions**: one for Huginn OS
  (formatted) and the EFI one (shared). **Encryption** (erase or beside): LUKS2 for the system with a plain /boot
  beside it, unlocked on the boot screen's glass pill.
- **The engine** (`/usr/libexec/huginn-install-engine`, polkit action `org.huginn.installer`; on the live system a rule
  lets the live user run it without a password) takes the plan as JSON on stdin, so passwords never touch a disk,
  and reports each step as JSON lines: partition (sfdisk), format, copy the system (unsquashfs from the live
  medium, with its percentage), the kernel (casper keeps it beside the squashfs), settings (fstab by UUID, crypttab,
  hostname, language, keyboard for the console, the sign-in screen and the desktop, time zone, the person in the
  groups that exist, password through chpasswd, signing in by yourself, a swap file sized to the memory and the
  free space), tidying away the live system's pieces (casper, the installer, its polkit rule), a new initramfs,
  GRUB with shim for Secure Boot (plus the firmware's fallback path when the disk is Huginn's alone) or BIOS GRUB,
  GRUB's own package from the ISO's pool/ so it keeps itself up to date, and its log kept without passwords. If a
  step fails it unmounts, closes what it opened and says why; the window offers the log and a way back.
- While it installs, the window becomes the installation: a line of the realm's light filling, what it's doing,
  and a slideshow of the apps waiting on the other side; Show Details for the log. Then Restart Now.

Tested: the engine for real against disk images (each partition through its own loop device), with a small Ubuntu
live system packed the way the ISO is: erase on UEFI, beside another system sharing its EFI partition, your own
partitions, and encryption as far as this machine allows (it can make a LUKS2 volume, not open one); then the
erased disk started in QEMU with UEFI firmware (shim, GRUB, the kernel, about 80 seconds without KVM), and signing
in on its console as the person the installer made, with her password, then checking from inside: Oslo time,
Norwegian, sudo, the EFI partition and the swap file. The window walked through every step in demo mode (21
checks). Two things in this test machine stand in for a real computer's: the EFI partition goes through FUSE (no
FAT in its kernel), and GRUB's which-disk questions are answered for it (no partition devices). Not tested here:
real disks and a real ISO, BIOS installs, an encrypted system starting, Secure Boot with Microsoft's keys (since checked, below), and Wi‑Fi.

**Secure Boot, for real (2026-11-28).** The ISO used to be made by grub-mkrescue, whose GRUB nobody signed, so a PC
with Secure Boot on (the default on most PCs sold with Windows since 2012) refused it, and Huginn could only be installed after
turning Secure Boot off in the firmware. Now `scripts/iso-boot.sh` makes the ISO (build.sh's `stage_iso` calls it):
Ubuntu's shim, signed by Microsoft, which every Secure Boot PC trusts; Ubuntu's GRUB for CDs, signed by Canonical,
whom shim trusts; MokManager; and the kernel, also Canonical's, which GRUB checks before starting it. All of it comes
straight from the image's own packages (shim-signed, grub-efi-amd64-signed), never re-signed: nothing of Huginn's own
needs a signature, because everything Huginn adds starts after the kernel. The files sit in an EFI partition appended
to the image (for USB sticks), which El Torito also points at (for DVDs); BIOS PCs get GRUB's El Torito image and a
hybrid MBR as before. One ISO for every PC. The installed system was already right (grub-install
`--uefi-secure-boot` with shim, and the installer's own pointer files in `EFI/ubuntu` and `EFI/BOOT`).
- The ISO's menu loaded `all_video`, which the signed GRUB hasn't built in and won't load from a disc: an error on
  every UEFI start. It now loads it only on BIOS (the signed GRUB has its screen drivers built in).
- NVIDIA's driver: the first start ran `ubuntu-drivers`, which isn't in the image, so that step could only fail. It
  installs ubuntu-drivers-common first now. ubuntu-drivers picks Ubuntu's own build, whose kernel modules Canonical
  signed, so the driver loads with Secure Boot on and there's no key to enrol (the installer's line says so now).
- With encryption and a TPM, the PIN is sealed to Secure Boot's state (PCR 7). Turning Secure Boot on or off after
  installing changes that state: the chip then won't open the disk and the password is asked instead, every start,
  until the PIN is enrolled again (`sudo systemd-cryptenroll --wipe-slot=tpm2 --tpm2-device=auto --tpm2-pcrs=7
  --tpm2-with-pin=yes <the disk>`). Simplest: leave the setting as it was when Huginn was installed.
- If a driver ever has to be built on the computer (DKMS, when Ubuntu has no signed build for the kernel), Secure
  Boot wants a key enrolled once, through MokManager at the next start. MokManager is on the ISO and on installed
  disks for that.

Checked in VMs whose firmware is a PC's (OVMF with Microsoft's keys enrolled and Secure Boot on; no KVM here, so about
five minutes), `scripts/tests/secureboot_real_check.sh` (with `scripts/tests/sbvm.sh`, which starts one VM and stops it
as soon as the kernel has said whether Secure Boot was on). An ISO made by `iso-boot.sh` exactly as the build makes
it, with the build's own menu and the image's kernel: started with Secure Boot on from a DVD and from a USB stick (the
kernel says "Secure boot enabled" and locks itself down), with Secure Boot off, and on a BIOS PC from a DVD and a USB
stick, with no GRUB errors on the way (one known message on a stick: the signed GRUB first looks for `/boot/` in the
FAT partition it started from, which it can't read, then finds the ISO beside it; the menu's first drawing wipes it).
The control: the same files made into an ISO by grub-mkrescue, which the firmware refuses ("Access Denied"), so the
check can tell the two apart. And a disk laid out as the installer leaves one: GPT, the EFI partition with shim and
the signed GRUB where grub-install `--uefi-secure-boot` puts them, the installer's own pointer files (from
`grub_pointers`), and the system on btrfs in subvolume `@`; started under Secure Boot twice, with GRUB in `EFI/BOOT`
(the erase mode) and with only shim's fallback there, which adds the boot entry and starts `EFI/ubuntu` (as when a
PC loses its entry). Not checked here: a whole installed system's own menu under Secure Boot (grub-mkconfig
can't run in this test machine), real PCs' firmware, and the TPM.

## Screen Sharing from the compositor (2026-11-27)

Sharing this screen no longer runs KDE's RDP server (`krdp`, now in not-wanted.list): Huginn's compositor serves it
itself (`compositor/src/rdp.rs`, on IronRDP's server, in a thread of its own), so any Remote Desktop app (Windows'
own, Microsoft's Windows App on a Mac or phone, FreeRDP) connects as before.

- **Asked for over the bus** by Screen Sharing (`org.huginn.Compositor`: `ShareStart(screen, port, name, password,
  certificate, key)`, `ShareStop`, `ShareStatus`), only while its window is open: the compositor stops sharing by
  itself if the app hasn't asked how it's going for 20 seconds (it closed or crashed). The password is no longer on
  any command line.
- **Network Level Authentication only** (CredSSP): the one-time password is proved before anything is shown, over TLS
  with this computer's own certificate (made the first time, `~/.local/share/huginn/sharing`, the key private to
  you). One person at a time. IPv4 and IPv6, or IPv4 alone where IPv6 is off.
- **The picture**: one screen (the first, or the one picked) or **all of them**, side by side as they're arranged
  (at the largest screen scale; RDP allows 8192 pixels each way), with the pointer. After each frame the compositor
  draws a shared screen again into a buffer of its own with a damage tracker of its own, so a picture is read back
  only when something changed, at most 30 a second; each screen's newest waits in a slot of its own, so a slow
  connection skips pictures rather than lag, and only the parts that changed go over the wire. Screens changing (one
  plugged in, a new resolution or arrangement) start the share again to match, same password.
- **Keys and the mouse** come back through the compositor's own input paths (`compositor/src/afar.rs`, an input
  backend of their own), so shortcuts, sticky keys and the rest behave as at the computer; a text-console switch from
  afar is ignored. **Characters** (phones' on-screen keyboards send characters, not keys) are typed with the keys the
  layout in use has for them; ones it hasn't (é on a US layout, emoji) go straight into the focused app's text field,
  the compositor acting as its input method (text-input; Qt and GTK apps take them).
- **Sound**: what's playing here, recorded from the default output's monitor (`pw-record`, 44.1 kHz stereo) while the
  viewer wants it (its "play on this computer" setting).
- **The clipboard**: text both ways (`wl-paste --watch` tells the viewer when something's copied here; text copied
  there is fetched at once and offered here with `wl-copy`).
- **The island** says "Your screen is shared" with Stop while someone is looking (the Privacy Report's watcher only
  sees PipeWire, which this doesn't use).
- **Not yet**: files on the clipboard (text only), the viewer's microphone.
- Seen with FreeRDP 3.32 in the nested session: the clipboard both ways with accented text; characters typed (é, ñ,
  not on the US layout, into the launcher's search and a Qt app's text field, in order), and through the bus as
  Phone's remote does; sound negotiated and streaming (from a stand-in for `pw-record`: the nested session has no
  PipeWire). All screens at once was only seen with the nested session's one screen. The last build (control
  characters from a viewer skipped) was only built, not run again.

## Huginn's own Qt look, and every app's menus in the top bar (2026-11-27)

Kvantum and qt6ct are gone (not-wanted.list). Qt apps that aren't Huginn's now load Huginn's own Qt look, two plugins
built into the image from `qt/` (C++, against the image's Qt):

- **The platform theme** (`qt/theme`, `QT_QPA_PLATFORMTHEME=huginn`): the realm's colours in dark or light, Inter and
  JetBrains Mono and the icon theme chosen in Settings, all from `~/.config/huginn/qt.conf` (`huginn_look.py` writes
  it from the realm; `/etc/xdg/huginn/qt.conf`, Aurora dark, until then). The theme watches the file, so open apps
  change with the realm, dark or light or the icon theme at once. Open and Save go through Qt's portal theme (so the
  windows are Huginn's own), asked for only when an app wants one; tray icons and the rest through Qt's plain Unix
  theme.
- **The widget style** (`qt/style`, "Huginn", Fusion underneath): rounded controls (7 px, as `radius.control`), cards,
  tab panes and menus (10 px; menus and tool tips see-through at the corners), the accent for what's chosen and for
  the button a dialog would press, ticks and dots in the accent, thin scroll bars with no arrows that widen under the
  pointer, round slider knobs on an accent track, flat tool bars, headers and tabs, menus with their shortcuts in a
  softer colour, and drop-down lists that open over themselves as a menu does.
- **Menus in the top bar**: a Qt app's menu bar leaves its window, and its menus are in the app's menu at the top left
  (and in the bar's row of menus), as Huginn's own apps' are: the plugin answers as `org.huginn.App.p<pid>` (`Menus`,
  `Trigger`, the same JSON as `apps/huginn_menu.py`). The app's About and Preferences come first (as About <App> and
  <App> Settings…) and its Quit last, with Huginn's window items around them; ticks and one-of-a-group choices show
  as ✓ and •; submenus open beside the menu; menus an app fills as they open are filled before they're read; the
  window in front is the one whose menus show; and shortcuts work as before with the bar out of the window. Only
  while Huginn's shell is there (otherwise the bar stays in the window), and not where `HUGINN_QT_MENUS=0` is set or
  `[Menus] top_bar=false` is in qt.conf.
- **GTK apps' menus too**, where GTK can: the compositor speaks GTK's own protocol (`compositor/src/gtkshell.rs`,
  gtk_shell1, written out in `compositor/resources/gtk-shell.xml`) and says it shows menu bars, so GTK 3 and 4 apps
  built on GtkApplication hide theirs and say where their menus and actions are; the window list carries that
  (`gtkMenus`) and the shell reads them (`shell/huginn_gtkmenus.py`: org.gtk.Menus, org.gtk.Actions) into the same
  app menu, About, Settings and Quit moved the same way, and does what's chosen (`org.gtk.Actions.Activate`).
- **What can't**: apps with no menu bar of their own (most GTK 4 and GNOME-style apps, browsers, Electron apps) keep
  Huginn's basic app menu. GTK 3 apps whose menu bar is a plain GtkMenuBar keep it in the window: the module that
  would hand those over (appmenu-gtk-module) fails on Wayland (it asks before the window exists). App Store
  (Flatpak) Qt apps run their own Qt, which can't load Huginn's plugins: they take the realm's colours (kdeglobals)
  in their runtime's own style and keep their menu bars; the App Store offers Ubuntu's own package of such an app
  where Ubuntu has it (see the next section). X11 apps keep theirs.
- **Updates** carry the two plugins ready-built (`prebuilt/huginn-qt-*`, made with `huginn_osupdate.py prebuilt-qt`),
  for exactly `qt/`'s sources and the Qt they were built with: a system with another Qt minor version keeps what it
  has and says so, and the session uses qt6ct where Huginn's theme isn't there. An update doesn't remove qt6ct or
  Kvantum (updates don't take packages away); nothing uses them.
- Seen in the nested session: a Qt app's menus in the top bar's app menu with its bar gone from the window (About and
  Settings first, Quit last, a radio choice, a submenu filled as it opened), and clicking an item in that submenu did
  it in the app; a GTK 3 app on GtkApplication the same way, its menus read through the compositor's window list.
- Tested: `qt_look_test.py` (41, and 4 pictures) with real Qt apps: what `huginn_look.py` writes, the style, colours,
  fonts and menu colour an app gets, an open app following a change of realm, the menu bar staying in the window with
  no shell or when turned off and leaving it with one, every part of `Menus` and `Trigger`, shortcuts with the bar
  hidden, a second window's menus, an app in a session called huginn starting at once (Qt's portal theme looks for a
  base theme by the session's name, and so made this one again, endlessly: fixed) and Open and Save after it;
  `gtk_menus_test.py` (21) with a real GTK 3 app on a bus of its own; `osupdate_test.py` for the ready-built plugins
  (the wrong Qt, other sources, other bytes). **Not tried with real apps people use (KeePassXC, Kate, VLC, GIMP…)
  or on real hardware**; Qt apps with unusual menus (made at the last moment, or on the window's own bar code) may
  need a look.

## The App Store's other source: Ubuntu's own packages (2026-11-27)

A Qt app from Flathub brings its own Qt and can't load Huginn's look or hand its menus to the top bar. Ubuntu's own
package of the same app runs on the system's Qt, so it can. The App Store now offers both, wherever Ubuntu has the app:

- **Which apps**: Ubuntu's AppStream catalogue (DEP-11, which apt fetches with the package lists once `appstream`
  is installed: now in the image), matched to Flathub's by AppStream id (ignoring case and `.desktop`), the ids an
  app says it provides, and its launcher's name (`apps/huginn_debapps.py`). Ubuntu's packages that only install a
  Snap (Firefox, Thunderbird, Chromium) are left out. A fresh system has no package lists: the store fetches them
  (PackageKit's refresh, no password) when they're missing or more than two days old, then says which apps Ubuntu has.
- **An app's page** says "Get it from" with both, side by side: **Ubuntu** (the system's own package, its version
  and size from apt; fits in fully; updates with Software Update; installing asks for the password) and **Flathub**
  (usually newer, sandboxed, updates in the App Store; for a Qt app, that its look and menus stay in its window).
  Apps on KDE's runtime (Qt apps) start on Ubuntu's, the rest on Flathub's; Get on a shelf takes that default. Once an
  app is in, the page says which it came from, the facts strip and Information show that one's, and Open starts it
  from its launcher (`gio launch`). Remove takes away the one that's in, and the store keeps the one left if both were.
- **Installing and removing** Ubuntu's go through PackageKit (`pkgcli`; the lists fetched first when old), else apt
  under the password prompt, in the same queue and with the same progress as Flathub's. Only package names from the
  catalogue, checked, are ever handed on. (Corrected 2026-12-05: installing Ubuntu-signed packages asks no password
  for an administrator at this computer, by `50-huginn-software.rules`, as asked for below; removing does ask.)
- Tested: `store_sources_test.py` (32): the catalogue reader and matching against made-up and Ubuntu's real
  catalogues (VLC, KeePassXC, Kate, Krita and OBS found; Firefox and Thunderbird left to Flathub), and the store
  itself with stand-ins for flatpak, pkgcli and apt-cache: defaults, install, open, remove, the queue, a failure.
  The page in two pictures (preview mode). **Not tried installing a real package** from the store.

## Bluetooth audio, and LHDC built on your own computer (2026-11-29)

**Bluetooth audio was missing.** PipeWire's Bluetooth plugin (`libspa-0.2-bluetooth`) is only a recommend of
`pipewire-audio`, so the image had none: headphones paired, but nothing played (WirePlumber: "PipeWire's BlueZ SPA
plugin is missing"). It's in `config/package-lists/10-base.list` now, with SBC, LDAC, aptX, aptX HD, LC3, Opus and
FastStream. AAC comes with *Media formats from Ubuntu* (below). `alsa-utils` came along too, to see a
sound card's channels and test speakers.

**LHDC, opt-in, and built on the person's computer.** Huginn OS ships no LHDC code, source or built.
Savitech's codec is in Google's Android source under Apache 2.0, but the terms around LHDC itself are vague.
A person who wants it ticks *LHDC, built on this computer* in the installer's Extras, or presses *Build LHDC* in
*Settings › Bluetooth*. `huginn-lhdc` then:

- downloads the encoder from Google's Android source (`platform/packages/modules/Bluetooth` at `android-17.0.0_r1`);
- uses it only if its git tree hash is the one Google published. The GitHub copy is a fallback for when Google can't be
  reached, and only the parts whose hashes match Google's are taken from it;
- builds it with Rust, and builds PipeWire's Bluetooth plugin with it (1.6.2 with PipeWire's LHDC V5 commits and
  Ubuntu's fixes, from `/usr/share/huginn/lhdc`);
- sets Ubuntu's plugin files aside with `dpkg-divert`, so Ubuntu's updates don't overwrite them;
- removes the build tools again.

*Remove* puts Ubuntu's files back. Settings follows the build while it runs, then offers *Restart sound* so it's used
straight away. A network failure is "try again later", not a failed try: the first start waits and tries again.
`third_party/lhdc/README.md` has exactly what's downloaded and checked.

Tested in the test root, for real, both ways (Google's folder, and the GitHub copy with Google refused), in about a
minute each. The encoder came out at 1.6 MB, and every build tool went again. A second of a 1 kHz tone, encoded through
the built codec the way PipeWire's sink drives it, gave 48 kHz / 24-bit, 100 packets at about 414 kbit/s. *Remove*
left Ubuntu's files as `dpkg --verify` expects. `scripts/tests/lhdc_test.py` has 65 checks, and the installer and
update tests still pass (60, 29, 86).

## Surround speakers and 3D sound for headphones (2026-11-29)

**Speakers** (*Settings › Sound › Speakers*, shown for surround outputs and HDMI):

- **Layout:** stereo to 7.1, from the card's own profiles, on the same connector.
- **Speaker test:** a drawing of the room. Click a speaker and it says where it should be. The sound goes in the
  output's own layout, so no mixing spreads it to the others.
- **Fill every speaker with stereo:** PipeWire's passive surround decoding, on by default
  (`/etc/pipewire/*/50-huginn-upmix.conf`). Voices go to the centre, below 150 Hz to the subwoofer, and the back
  speakers play 12 ms later. Turning it off writes the person's own file of the same name.
- **Send to my receiver untouched:** Dolby Digital, Dolby Digital Plus and TrueHD (Atmos rides in both), DTS and
  DTS-HD. These go over HDMI or optical for a receiver that decodes them, so there's nothing to license. Huginn's own
  players don't send bitstreams yet; apps that do (Kodi, mpv) use it.

**3D sound for headphones** (Settings › Sound, and a *3D Audio* tile for the Control Centre):

- A 7.1.4 virtual speaker set. Each speaker is heard through a dummy head's ears, from where it would stand
  (ITU-R BS.2051 System J).
- The responses are the SADIE database's Neumann KU100 (University of York, Apache 2.0, from Google's Resonance
  Audio), made into one file by `scripts/make-huginn-3d.py`. It's a PipeWire filter chain with 24 convolvers
  (`/usr/share/huginn/spatial`), run by `huginn-3d.service`.
- It's a WirePlumber smart filter, and `huginn_3d.py` steers it through the "filters" metadata. It only ever sits
  in front of headphones: Bluetooth or USB headphones and headsets, or a jack with headphones in. It steps aside
  for speakers, and follows WirePlumber's own Bluetooth loopback to the device behind it.

**Bluetooth AAC** (AirPods and similar) is in Ubuntu's `libspa-0.2-modules-extra`. It's about 75 MB because of the
ONNX runtime it also carries, so it comes with *Media formats from Ubuntu* (the installer's Extras, installed at the
first start) rather than in the image.

**Tests:**

- `sound_test.py` (41 checks): the responses (each side's ear, the far ear later), the graph, which outputs are
  headphones, steering, layouts from real card profiles (analog, HDMI `-extra1`), passthrough, and the speaker
  test's sound.
- `sound_real_check.py` (9 checks) runs PipeWire, WirePlumber and its PulseAudio server for real, with test
  headphones and a 5.1 output. It found the first version passing sound through untouched, because recording a
  sink's monitor gets the smart filter's input. The checks now record the sink's own ports: a click from the front
  left comes out spread over time, the right ear 13 samples later, and later still from the side. Stereo fills all
  six speakers, or only the front two once turned off. The back-left test plays from the back left only.

## Eclipsa Audio (IAMF) in Music, Video, Tempo and Clips (2026-11-29)

Eclipsa Audio is the name Google and Samsung give IAMF, the Alliance for Open Media's immersive audio format.

**Playing** (Music and Video; IAMF in .mp4 and .m4a, or a bare .iamf stream):

- AOM's own decoder, libiamf, is built into the image as `/usr/libexec/huginn/iamfdec` (`third_party/libiamf`, by
  commit in `SOURCE.txt`; its binaural renderer and test streams left out).
- A file is rendered once to 7.1.4 and kept in `~/.cache/huginn/eclipsa`: lossless WavPack up to 20 minutes, Opus
  at 768 kbit/s beyond. The oldest go once the folder passes 8 GB.
- The player keeps the picture and the clock. The sound goes to PipeWire as 7.1.4 and follows the player within a
  quarter second, starting again after a seek, a speed change or a pause (`apps/huginn_iamf.py`, `Engine.qml`).
- PipeWire places it on whatever is playing: 7.1.4 speakers as they are, 5.1 or stereo folded down, headphones
  through 3D sound.

**Making:** Tempo's Export › *Eclipsa Audio (IAMF)* (.m4a), and Clips' *With Eclipsa Audio* preset (.mp4 with an
H.264 picture). FFmpeg makes it: one audio element in the mix's own layout (stereo, 5.1, 7.1 or 7.1.4), Opus at
96 kbit/s a channel, and a mix with stereo and the native layout, carrying the loudness measured (EBU R128).

**Not done:** IAMF's own binaural rendering (3D sound covers every pair of headphones). Clips' chapters go in a list
beside the video, because FFmpeg can't copy IAMF's groups into a new file.

**Licence:** libiamf is BSD-3-Clause-Clear with the AOM Patent License 1.0, both in `/usr/share/doc/huginn-iamf`.

**Tests:** `iamf_test.py` (23 checks: FFmpeg's arguments for each layout, 7.1.4 tones made, rendered and back on
their own channels, a stereo song, a video, the cache); `iamf_real_check.py` (9, PipeWire running for real: every
speaker of a 7.1.4 output plays its own tone, a 5.1 output gets its six, and the follower's seek, pause and speed).
Tempo's and Clips' tests now export it too (58 and 88 checks).

## Devices: gaming mice and keyboards, and game lighting (2026-11-29)

A new app, **Devices** (`apps/huginn_devices.py`, `apps/qml/Devices.qml`), with a background service started with
the session. It works now with the Razer Viper Ultimate (cable and receiver), its Mouse Dock, and the DeathStalker V2
Pro (full size and TKL, cable and receiver).

**How it talks to them** (`apps/huginn_razer.py`): each setting is one 90-byte feature report to one USB interface,
through hidraw, in user space. The layouts, transaction ids and timings are the ones the OpenRazer project worked
out (GPL-2.0); the code is Huginn's own. No kernel module, so nothing has to be signed for Secure Boot. Only an
allowed list of commands is ever sent: reads, DPI, polling, sleep, the battery warning and lighting. Nothing that
changes the device's mode, pairs a receiver or writes firmware.

**Access** (`/etc/udev/rules.d/70-huginn-razer.rules`): the person at the computer gets only the interface each
model's settings go through (0 for the mouse and dock, 2 for the keyboard's receiver, 3 for its cable). The other
interfaces carry the keys and the pointer and stay with the system.

**The app:** the device drawn in its own lighting, battery, firmware; lighting (off, steady, breathing, colour cycle,
wave, reactive, starlight, as each model has them), colours, speed, brightness, and the same lighting on every
device; up to five DPI stages with a slider, polling rate 125/500/1000 Hz; sleep after and the battery warning.
Changes go in at once. A sleeping wireless mouse gets them when it wakes.

**The service** puts each device's settings back whenever it appears, reads batteries every minute into
`$XDG_RUNTIME_DIR/huginn/devices.json` and warns once when one runs low. The top bar shows a device's battery when it
reaches its warning level; the Control Centre lists every wireless device's battery.

**Game lighting** (`apps/huginn_lighting.py`, Devices › Game Lighting), set for the desktop and per game:

- *Their own effects*: nothing is sent; each device plays its own.
- *Keys*: a base colour with the game's keys picked out (WASD, shooter, MOBA or arrows), on Chroma's keyboard grid.
- *Sound*: the keyboard as a spectrum of what's playing, the mouse and dock pulsing with it (PipeWire's output,
  analysed and thrown away, only while this mode is on).
- *Events*: Counter-Strike 2 (health bar, flashbangs, burning, the bomb's beat) and Dota 2 (health, mana), from
  Valve's Game State Integration. Turning it on puts a small file in each game's own cfg folder; off takes it out.
- *Games' own Razer Chroma lighting*: Huginn answers Chroma's REST API at `http://localhost:54235/razer/chromasdk`,
  as Razer's software does on Windows: sessions, effects made and used by id, heartbeats, static, custom and
  custom-key grids for keyboards, the mouse's grid. While a game has a session open its lighting comes first.

Moving lighting goes out as custom frames, each device by its own writer that only sends the newest frame (a
wireless mouse takes about 60 ms a report). When a mode ends, each device gets its own effect back.

**Not done yet:**

- A stand-in for Razer's `RzChromaSDK64.dll` inside Proton, for games that use the native SDK rather than REST. It
  will be off by default for games with anti-cheat.
- Lighting from the screen's edges (the compositor has to share them).
- Key remapping and macros through the compositor.
- The Corsair Virtuoso Max: done the same day, below.

**Tests:** `devices_test.py` (75 checks), without a device:

- every effect's arguments, byte for byte as OpenRazer's driver builds them, and refusing anything outside the list;
- a pretend device for battery, DPI and stages, polling, sleep, brightness, frames and sleeping;
- finding devices in a made-up `/sys` by the right interface;
- hidraw's 91-byte buffers with the ioctls stood in for;
- the settings and the service;
- Chroma's REST API for real over HTTP;
- game state, the running game, and the engine drawing on devices then handing them back;
- the udev rule, and the app in demo mode.

**Not tried with the real devices yet.**

### Corsair Virtuoso Max Wireless (2026-11-29, later)

`apps/huginn_corsair.py`, new. Its commands come from four recordings of iCUE on Windows (USBPcap and Wireshark):
iCUE idle; each setting changed and put back; noise cancelling, brightness and mic boost again; and the headset
turned off and on, which has iCUE's start-up. The
receiver (1b1c:2a02) takes 64-byte reports on its control interface (USB interface 4, endpoints 02 and 83), for
itself (`08`) or the headset (`09`), and answers each one; the headset also sends news of its own:

| What | Report | Notes |
|---|---|---|
| Set a property | `02 09 01 <prop> 00 <value, 4 bytes LE>` | answer `01 01 01 00` |
| Read one | `02 09 02 <prop> 00` | answer `01 01 02 00 <value LE>` (the answer doesn't name the property) |
| Still here | `02 08 12`, `02 09 12` | iCUE, every 24 s |
| Lights | `02 09 06 00 <len LE32> 12 00 <R G B ×6>` | to handle 0 |
| A button | `03 01 02 <bits>` | 01: the mute button; iCUE then mutes the mic itself (UAC SET_CUR on feature unit 6) |
| A change | `03 01 01 <prop> 00 <value>` | the cable (48), charging (10), put on (d0: iCUE writes the lights again) |
| The headset came or went | `03 00 01 36 00 <2 or 0>` | from the receiver |
| Take the lights | `02 09 01 03 00 02`, then `02 09 0d 00 22` | iCUE's start-up: it found `03` = 1 |

Properties: brightness `02` (0–1000), who drives it `03` (1 the headset, 2 the computer), sleep on `0d`, sleep after
`0e` (ms), battery `0f` (tenths of a percent),
battery state `10` (1 charging, 2 on battery), sidetone `47` (0–1000), cable `48`, noise cancelling `d1` (0 off,
1 on), voice prompts `d4` (0 off, 2 on).

Not in the recordings, so read from the pattern and the Commander Core's protocol (liquidctl's notes): closing the
lights' handle (`05 01 00`, the same form iCUE used for another handle) and Transparency as `d1` = 2. My first
guess for the lights' handle (`0d 00 01`, from the Commander Core) was wrong; the start-up recording showed `22`.
A headset turned off and on comes back driving its own lights (`03` = 1), so iCUE takes them again each time.
Mic volume is ordinary USB audio (PipeWire has it). Mic boost and "LED off while the mic is on" send nothing:
iCUE does them on the computer.

**What Huginn does with it:**

- Sets only what the person changes in Devices. The headset's own settings stay until then.
- Its lights stay its own until a colour is picked. Then Huginn takes them (`03` = 2), and because the headset then
  leaves its mute button to the computer (as with iCUE), the service mutes and unmutes its microphone in PipeWire
  (`wpctl set-mute … toggle` on the headset's own source). When the receiver says the headset came back, its
  settings and colour go back in at once (and its colour when it's put on, as iCUE does). Every 20 s it sends
  "still here" and checks the headset is still driven, in case news was missed. "Its own" and the service stopping
  (logging out) give the lights and the button back.
- Battery in the top bar and the Control Centre, as for the mouse and keyboard.
- Only the reports `report()` allows can be sent: the properties above, the lights' handle, and "still here".
  Nothing that pairs, updates firmware or writes the headset's stored lighting.
- Access: `70-huginn-corsair.rules` gives the person at the computer interface 4 only. Interface 3 (the volume
  wheels) and the sound stay with the system. Whether hidraw wants a report number in front is read from the
  report descriptor.

**The app:** a headset page with its battery; noise cancelling (Off, On, Transparency), sidetone, voice prompts;
lighting (its own, a colour, or off) and brightness; sleep after (never, 5, 10, 30 or 60 minutes).

**Tests:** `corsair_test.py` (49 checks): every report byte for byte against the recordings, taking the lights
included; the refused ones; a
pretend headset for settings, lights, sleeping, refusals, the mute button and news; the link over a real socket
(an answer found among news and a stale answer, numbered and unnumbered, unplugged); finding the receiver in a
made-up `/sys`; the manager and the service (the colour put back when the receiver says the headset is back, and
when it's put on; the mute button only while
Huginn has the lights, the lights given back on logout); PipeWire's source picked from `pw-dump`; the udev rule;
the app in demo mode. `devices_test.py` still passes (75).

**Not tried with the headset yet.** Two small things are readings, not recordings (above). If the lights don't
change, the rest still works: each setting is sent on its own.

### Code's languages wouldn't go in on an installed system (2026-11-29, testing y)

"The packages weren't put in (Error: Failed to obtain authentication.)", with no password asked for. pkgcli only
lets polkit ask when it runs in a terminal: started by an app it tells PackageKit `interactive=false`, polkit isn't
allowed to ask, and installing (`org.freedesktop.packagekit.package-install`, auth_admin_keep) is refused. In the
live session a polkit rule says yes to everything, which is why it worked there and in the VM. Newer PackageKit
made every client non-interactive unless it says otherwise (KDE had to change Discover and DrKonqi for the same
reason).

`apps/huginn_pk.py` (new) speaks to PackageKit over D-Bus itself with `interactive=true`, so polkit asks Huginn's
password prompt: refresh, then Resolve (this computer's architecture, else "all"; what's in already is left), then
InstallPackages with only trusted packages; RemovePackages for the App Store. Its last line says why in a sentence
("The password wasn't given, so nothing was changed.", "Ubuntu has no package called …"). Code's languages and
Huginn AI (`huginn_packages.py`) and the App Store (`huginn_debapps.py`) use it. Software Update keeps pkgcli: PackageKit
lets the administrator update without a password.

Checked against the real PackageKit in the build root, as an ordinary user: fetching the lists, putting in `hello`,
"Already in.", an unknown name, taking it out; and without permission, this says the password wasn't given where
pkgcli says "Failed to obtain authentication". PackageKit's own log shows `interactive=true` from this and
`interactive=false` from pkgcli. `pk_test.py` (17 checks) against a stand-in; `store_sources_test.py` updated (32).

Then, asked for by the person testing: **no password to put software in.** `/etc/polkit-1/rules.d/50-huginn-software.rules`
says yes to `org.freedesktop.packagekit.package-install` for an administrator (the `sudo` group) signed in at this
computer, as Flatpak's own rule already does for apps from Flathub. Only signed packages from Ubuntu's archive:
an unsigned one still asks, as do taking packages out and everything else. The cost: any program running as that
person can now put in a signed Ubuntu package without asking. polkit loads the rule without complaint in the build
root; `pk_test.py` checks what it allows (19 checks).

## Tested in a VM, start to finish (2026-11-29)

Today's ISO in QEMU without KVM: UEFI with Secure Boot on (Microsoft's keys), 2 processors, 3.5 GB, software
drawing, an empty 40 GB disk, networking through a proxy. Then every app, and Huginn OS updating itself.

**What worked**: Secure Boot from the ISO and from the disk (shim, GRUB, the signed kernel); the live session and
the installer's windows (language, keyboard, network, Erase, Extras, Apps, You, time zone, Safety, Erase and
Install, about 20 minutes here); "Huginn OS is ready" and Restart Now; the sign-in screen (a wrong password said
so, then the right one); the first sign-in's welcome, Make it yours (Bifröst, light) and the five-step tour; lock
after idle and unlock; Software Update finding the next version on GitHub, fetching and checking it in the
background, putting it in at start-up before the sign-in screen (12 files, the compositor included), and again
from Settings with **Finish Now** through Huginn's password prompt; a restore point before each software change;
Ubuntu's package lists and "Everything is up to date".

**Every app** opened in the signed-in session and was looked at: all 52, plus the browser and the terminal, run
with nothing in their output but software drawing's notice. The App Store says "No catalogue yet" where Flathub
can't be reached; Translate offers to fetch its translator; Camera, Scan, Phone and Print say there's no camera,
scanner, phone or printer.

Fixed along the way:

- **No keyboard or pointer after signing in.** The session's compositor starts behind the sign-in screen, where
  the devices can't be opened, and libinput never tried them again. It now waits for the switch to open them.
- **"Keep Trying Huginn Meanwhile" left the installer on screen**, frozen: a full-screen window that's minimised (or
  sent to another space) is now taken off the screen, and fills it again when it comes back.
- **The media formats and printer drivers chosen in the installer were given up on**: with Ubuntu's archive out of
  reach, `apt-get update` "worked" with no lists, each install failed, and three tries in 25 minutes ended it. An
  archive out of reach now waits and tries again without counting.
- **Updates put the installation drive's pieces back** (casper, the installer, and the live session's polkit rule
  that lets its account do anything without a password). They're left out now, and taken away if an older update
  brought them.
- **Maps was blank**: the tile server reached the map after its plugin had started.
- **"Show …" in an app's menu on the dock started a second copy** when the app was running (a second installer
  beside the one installing); it now brings the window forward, minimised or not. The dock's window list cuts a long
  name short instead of running it under New window.
- **The computer went to sleep halfway through installing** what was chosen in the installer (15 minutes without
  use, the default on mains power). The first-start job and the update service now hold the computer awake while
  they work, and the session doesn't lock and try to sleep while the system holds it.
- The ready-built compositor in `prebuilt/` was for older sources, so updates couldn't bring it; phones over USB
  needed `mtp-probe` (`libmtp-runtime`).

A second install from the fixed ISO confirmed the fixes: the pointer and keyboard work straight after signing in,
Keep Trying hides the installer and the dock brings it back full screen, the media formats waited for the archive
and then went in, and none of the installation drive's pieces are on the installed system.

Not covered by a VM: a real graphics card, Wi‑Fi, Bluetooth, a TPM, sound out of speakers, a camera, and waking
from sleep (QEMU's emulated firmware doesn't come back from it). Six apps that
use NumPy (Clips, Easel, Machines, Photos, Scan, Tempo) stopped at once on the VM's made-up processor (OpenBLAS took
it for an old AMD chip and used instructions it doesn't have); told the processor's kind
(`OPENBLAS_CORETYPE=Nehalem`), as a real one tells it, they open and work.

## The App Store, rebuilt: a sidebar, Today, Kits and Your Apps (2026-11-29)

The store's eleven sections no longer fit in one bottom island, so they moved to a sidebar (only icons in a window
under 900 points wide), as in Settings: **Today**, **Kits**, the categories, and **Your Apps** (Installed, Updates
with its count). Nothing on its pages needs someone writing every week (`apps/huginn_storefront.py`):

- **Today**: the kit of the week (it turns each Monday), the **App of the Week** from a list written once
  (`apps/data/store/picks.json`: 26 picks with a line each, half a year before anyone adds more; one the catalogue
  hasn't is passed over), and Flathub's own **trending** and **new** lists, fetched at most once a day from
  flathub.org's API (the request carries nothing about the person; kept in `~/.cache/huginn/store-shelves.json`; offline,
  the last lists stay), with **Recently updated** from the catalogue's own release dates (no network).
- **Kits** (`apps/data/store/kits.json`): each starts from Huginn OS's own apps, already here, and adds only what they
  don't do, from Flathub. A Huginn app is in a kit only where it's the right tool for that work, so Make a game has Code,
  Easel and Tempo and adds Godot and Blender; Record and produce has Tempo and adds Audacity, which edits and cleans up
  recordings better than anything of Huginn's yet (MuseScore is there, unticked, for sheet music); Edit and stream has
  Clips and Tempo and adds OBS Studio; Draw and lay out has Easel and Fonts and adds Scribus (Inkscape unticked). Each
  added app can be unticked. Get asks first, naming the apps and what they download; they go in one after another
  through the store's queue, from where each would come by itself (Flathub, or Ubuntu's package for a Qt app). Huginn's own
  apps open from the kit.
- **Your Apps**: every app here as a card, Open (or Update, where one is waiting), Remove; the updates ready with Update
  All; filters for updates, Flathub, Ubuntu and web apps.
- **An app's page**: a band in its colour with the one button beside it, Flathub or Ubuntu as a switch with a line
  on what each means (it was two big cards), the kits it's in, then the facts, pictures and information as before.
- Tested: `storefront_test.py` (23: the kits and picks as shipped and as odd files, the weekly turn, sizes, Flathub's
  shelves kept a day and kept offline, Flathub alone asked) and `store_ui.py` (20: every page in the demo, a kit got
  after the question, the narrow sidebar, no QML complaints), with `store_sources_test.py` (32) and three seeds of the
  any-app fuzz clean. The demo catalogue gained the apps the kits add.

## Zero KDE: the sweep of 2026-11-28

Checked again from the package lists (every list's packages and their dependencies, as apt walks them with
recommends off): no KDE package comes in. The one door left was GnuPG's: gpg-agent needs a pinentry, and the only
graphical one that could be chosen (pinentry-qt) brings two KDE Frameworks libraries. So GnuPG now asks in Huginn's
own window: **`apps/huginn_pinentry.py`** (`/usr/libexec/huginn-pinentry`, named in `/etc/gnupg/gpg-agent.conf`)
speaks gpg-agent's Assuan protocol (descriptions, prompts, errors, a new passphrase typed twice, CONFIRM and MESSAGE,
cancel as GnuPG's own error), shows `apps/qml/Pinentry.qml` (the administrator prompt's glass card, with a key), and
hands over to pinentry-curses on a text console. Before, a passphrase asked for in the graphical session (Git signing
from Code, Passwords' exports) had only the text pinentry, with no terminal to show it. pinentry-qt joined
`not-wanted.list`. The build now also clears KDE libraries an older chroot kept marked as asked for (built with
`--from customise` on a chroot from before KDE left, 80 such packages were still there: marked as dependencies, apt
takes the ones nothing needs), then lists any KDE package still in the image (`kde-left.txt` in the work folder)
and says so loudly. Kept on purpose: `kimageformat-plugins` (KDE's plugins for Qt's own image reading, so Photos
and Easel open HEIC, AVIF, JPEG XL and more) and the small archive library they need. `pinentry_test.py`: 16 checks, among them a real gpg-agent encrypting and decrypting
with a passphrase through the pinentry's own conversation.

## Zero KDE: the shell's windows on Huginn's own module (2026-11-27)

The last KDE code in the image was what the shell stood on: KDE's layer-shell-qt (how the bar, dock, launcher,
widgets, sign-in and lock screen become layers of the desktop), two QML modules for NetworkManager and BlueZ, and
KConfig's command-line tools. All four are gone; a fresh install brings no KDE program or library, only Breeze's
icons (under Huginn's) and pointers, as artwork.

- **`org.huginn.layershell`** (`qt/layershell/`, C++, built with the Qt look by `build_qt`): a QML module that makes
  a Qt window a layer surface (wlr-layer-shell, version 5) through QtWaylandClient's own shell-integration hook. It
  takes the same properties the shell already set (layer, anchors, exclusive zone, keyboard focus, scope, screen,
  "on the active screen"), so `Shell.qml`, `Greeter.qml`, `Locker.qml` and `SessionLayer.qml` changed only their
  import. Popups (menus, tooltips) hang from the layer as `get_popup` children. The protocol file is wlroots' (MIT),
  with one argument renamed (`namespace` is a word C++ keeps for itself).
- **A system updated from before** has the module once its update brings the Qt parts (Software Update's prebuilt
  `huginn-qt-layershell*`), and until then `shell/huginn_layerfallback.py` points the shell, sign-in and lock screen
  at a stand-in of the same name that loads KDE's module, which such a system still has (updates don't take packages
  out). A fresh install has no stand-in to fall back on and doesn't need one: `build_qt` stops the build without the module.
- **Networks and Bluetooth**: the shell already asked NetworkManager and BlueZ itself over D-Bus; the KDE modules for
  them were installed and never imported.
- **Settings** writes its INI files itself (`kconfig_write`; kwriteconfig6 is gone) and no longer calls KWin over
  D-Bus: the compositor reads the same files (night light, zoom, colour filters, sticky and bounce keys, the pointer's
  size) when told to `ReloadAccess` / `ReloadInput`, and mice and touchpads come from its `Pointers`. The unused
  KWin rounded-corners build step is gone from `build.sh` too.
- `config/not-wanted.list` names all of them, so a chroot built before loses them as well.
- Tested: the nested session on the new module (the bar's exclusive zone, the dock, widgets, the tour, the
  launcher taking the keyboard and finding Calculator, the lock screen) and the same with the stand-in;
  `greeter_test.py` (46) and `locker_test.py` (14) both ways; `osupdate_test.py` (70, the five Qt parts);
  `qt_look_test.py` (41); `ci-smoke.py` (56). A fresh install simulated from the package lists brings no KDE code.

## Older GTK 3 apps' menu bars in the top bar (2026-11-27)

GtkApplication apps already hand their menus to the top bar through the compositor (gtk_shell1). Older GTK 3 apps
build a menu bar widget themselves (GtkMenuBar: Audacity, Geany, Thunar, FileZilla, Pidgin, wxWidgets apps), and
appmenu-gtk-module, which once moved those, doesn't work on Wayland. Huginn now has its own: `gtk/menus.c`, a GTK 3
module (`libhuginn-menus.so`).

- **Loaded into every GTK 3 app** of the session: `huginn-desktop-session` sets `GTK_MODULES=huginn-menus` when the
  module is installed. (GTK on Wayland takes modules from nowhere else; settings.ini's `gtk-modules` is for X11.)
- **While Huginn's shell is on the bus**, an app answers as `org.huginn.App.p<pid>` (`Menus`, `Trigger`), like Qt
  apps and Huginn's own, so the shell needed no change. A window's menu bar is hidden (no room is kept for it); one
  in a header bar, toolbar or popover is left where it is. Its shortcuts keep working: GTK only lets a menu item's
  shortcut act while its menu bar is showing, so the module tells it yes (`can-activate-accel`). If the shell goes
  away the menu bar comes back, and whatever the app did with it meanwhile (shown, hidden) is kept.
  `HUGINN_GTK_MENUS=0` leaves an app's menu bar alone.
- **The menus as GTK shows them**: each one is opened as GTK opens it (`activate`), so menus an app fills as they
  open have their items (Open Recent); labels without mnemonics; shortcuts from an accel group, an accel path
  (GtkUIManager) or a GMenuModel; check and radio items, greyed and hidden ones, separators; About, Preferences and
  Quit moved to where Huginn has them. The window in front decides, and a dialog counts as its window.
- **Built** by `build_gtk_menus` (`gtk/build.sh`, against the image's GTK; the compiler and headers go again).
  **Updates** carry it ready-built (`prebuilt/huginn-gtk-menus.xz`, `huginn_osupdate.py prebuilt-gtk`), for exactly
  its sources; GTK 3 keeps its module interface, so any GTK 3 loads it.
- Not reached: GTK 3 apps from Flathub (their sandbox has its own GTK and no Huginn module) and GTK 2 apps (which
  print a one-line note that they couldn't load it).
- Tested: `gtk3_menus_test.py` (49) with a real GTK 3 app (`gtk3_menubar_app.py`: a menu bar built item by item and
  one from a GMenuModel, with a stand-in shell on a bus of its own): the menu bar leaving and coming back with the
  shell, the menus as read, doing items, shortcuts with the menu bar gone, a dialog, a header bar's menu bar left
  alone. In the nested Wayland session with Huginn's shell: the menu bar gone from the window, Sketchbook's menus in
  the top bar (picture checked), Large chosen there and Ctrl+N pressed in the window both reaching the app. And with
  **Geany 2.1** (Ubuntu's): its whole menu bar in the top bar (File … Help, greyed Save, shortcuts, Preferences as
  Settings), File › New from there and Ctrl+N in the window both opening a document. An app that gives itself no name
  goes by GDK's ("geany" → "Geany"). `osupdate_test.py` (81). Not yet tried: wxWidgets apps (Audacity, FileZilla).

## Huginn's shapes for GTK 3 apps (2026-11-28)

GTK 3 apps wore Huginn's colours on Adwaita's shapes. `themes/Huginn/gtk-3.0/shapes.css` (brought in by both
`gtk.css` and `gtk-dark.css`) now gives them Huginn's shapes over Adwaita's drawing, as Huginn's Qt style does over
Fusion's, so a GTK app and a Qt app side by side look alike:

- Controls with 7 px corners (the tokens' control radius), roomier buttons, and a soft ring of the accent round
  whatever has the keyboard; linked buttons stay joined.
- Pill switches with a round, shadowed knob; round radio buttons and softly squared checks; thin pill sliders,
  progress and level bars; scroll bars as thin pills that thicken under the pointer.
- Lists, sidebars and cards with 10 px corners, sidebar rows rounded within them; tabs rounded at the top, the chosen
  one underlined in the accent (Adwaita's own, more specific rule had kept drawing it in Adwaita's blue: fixed).
- Menus and pop-ups with 10 px (12 px) corners, room round their items and the items rounded within them; rounded
  tooltips.
- Windows GTK draws itself with Huginn's 14 px corners (square when maximised or tiled), a roomier header bar with a
  semibold title, and round window buttons on a soft pill, the close one red under the pointer.
- Each person's copy of the theme (`~/.local/share/themes/Huginn`, for App Store apps) follows at their next sign-in,
  and updates bring the file like any other.
- Tested: `gtk_shapes_test.py` (8) in a real GTK 3 window: GTK reads it with no parsing error or warning; buttons,
  entries and the suggested button come out with 7 px corners, switches as pills, menus with 10, the header bar 44 px
  tall; and a picture of the same controls before and after (checked: rounded controls, pill switch, round window
  buttons, the accent under the chosen tab).

## Huginn's icon theme on its own: no Breeze underneath (2026-11-28)

Huginn's icon theme used to inherit Breeze's for anything it didn't draw itself. It now answers every name apps ask
for, and Breeze's icons leave the image: with the pointers above, nothing of KDE's is left, artwork included.

- **What "every name" means** (`scripts/icon_names.py`): freedesktop's Icon Naming Specification in every context
  (actions, apps, categories, devices, emblems, faces, file kinds, places, statuses) and what GTK and Qt ask for
  themselves (menus, entries, sidebars, Wi‑Fi and battery levels, power profiles, alignment, call states…): 432
  names. 191 were missing.
- **New line glyphs** (`scripts/icon_glyphs_more.js`, 77 of them, in `Glyph.qml`'s own drawing language and read
  only when the theme is drawn, so the shell's glyphs don't grow): 21 faces, signal and battery levels, view layouts,
  check and radio marks, alignment, text direction and indents, an aeroplane, a gauge for power profiles, a dial
  pad, a touchpad, a floppy, a tape, an hourglass, a spinner and more.
- **Composed from glyphs already drawn** (`COMPOSED` in `scripts/icon_symbols.py`, 98 names): a glyph with a small
  one at its foot in a gap of its own (contact-new is a person with a plus; printer-error a printer with "!"), one
  crossed out (notifications-disabled, bluetooth-disabled), mirrored or turned (sidebar end, rotate left, the
  vertical alignments), and emblems (the glyph in a ring). The small glyphs are drawn heavier so they keep the
  stroke's weight.
- **Standard app and category names** (accessories-calculator, applications-games, preferences-desktop…) show
  Huginn's own app tiles (`APP_TILES` in `scripts/make-icons.py`).
- `index.theme` inherits only `hicolor` (the apps' own icons); `breeze-icon-theme` and `kf6-breeze-icon-theme` are in
  `not-wanted.list`, and a fresh install simulated from the package lists brings no KDE package at all. The icon
  wrapper no longer looks in Breeze for apps' own icons.
- Fixed on the way: the settings portal still told apps their GTK theme was "Breeze" (gone since Huginn's own GTK
  theme came in); it says "Huginn" now. Drawing the theme again also brought 40 device and status pictures up to
  date with their current sources (they had been drawn with an older fitting).
- Tested: `icon_coverage_test.py` (16): all 432 names found by Qt's own lookup (`QIcon.hasThemeIcon`) and GTK's
  (`Gtk.IconTheme`), a -symbolic one as an icon GTK recolours, every one of the theme's pictures valid SVG, the line
  icons in the text colour, the tree's icons exactly what the sources make, and what the compositions draw (a badge
  in the corner, a line across, a true mirror, a ring). `ci-smoke.py` (56), `portal_more_test.py` (23),
  `osupdate_test.py` (82).

## Huginn's own pointers (2026-11-28)

Breeze's pointers (KDE's artwork) are replaced by Huginn's own: `pointers/make_pointers.py` draws every pointer an
app can ask for and packs them as an X cursor theme.

- **The look** (redrawn the same day: the first shapes were generic and the finish wasn't the shell's): shapes of
  Huginn's own and the shell's glass. The arrow is a notched dart (a raven's quill, no stem); a link lights Huginn's
  orb inside the dart; things to take hold of are rounded grips with dots, not hands; the two-way pointers end in dart
  heads; the pencil is a quill. Each is dark glass lit from above (a gradient, then a sheen across its top half), a rim
  running teal to violet over a dark hairline (so it holds on white too), a soft teal glow and a shadow. Frost (light
  glass) is a flag away. The busy pointer is the orb with a light running round it (16 frames, 55 ms each); "working
  in the background" is the dart with a small turning orb. Copy, link, menu, ask, no-drop and move are the dart with
  a badge in the orb's colours.
- **The realm's colours, and a busy pointer of its own** (later the same night): the busy pointer is now a solid drop
  of the realm's light, with no ring round it: bands that run into each other like the aurora (not macOS's pinwheel of
  separate colours), an inner layer turning the other way and fading out, so it seems to swirl, lit from the top left
  (QConicalGradient, drawn with QPainter). The rims, the link's orb, the badges, grips and the quill's line take the
  realm's colours, and the glow is fainter. Each realm has its own theme (`--realms`: Huginn is Aurora's, then
  Huginn-Bifrost, Huginn-Muspelheim, Huginn-Niflheim); Settings lists Huginn once, and the look (`huginn_look.py`)
  swaps to the realm's own when the realm changes, as long as the pointers are Huginn's. Updates draw all four. QtSvg can't clip or blur, so the sheen, glow and shadow are drawn in layers with
  QPainter.
- **Huginn Plain**: the same pointers with an ordinary outline, white round the dark glass (near-black round frost),
  and no glow round them, for anyone who finds the realm's rim too much. The marks, badges and busy drop keep the
  realm's colours. Each realm has its plain theme too (Huginn-Plain, Huginn-Bifrost-Plain, …; `--plain` for one);
  Settings › Appearance › Pointer lists Huginn Plain just after Huginn, and the look keeps plain ones plain when the
  realm changes.
- **Every name**: 30 drawn (CSS's names: default, pointer, text, wait, progress, help, grab, the eight resizes and
  the rest), 120 names in all with X's old ones, GTK's, and Qt's hashed ones. Sizes 24, 32, 48 and 64.
- **Made with Qt alone** (QtSvg, offscreen), so the image build and updates draw them on the machine itself and no
  pictures are kept in the tree. `--sheet` makes a picture of the looks.
- **Where**: inside Huginn's icon theme (`/usr/share/icons/Huginn/cursors`, as Adwaita keeps its pointers in its
  icons), so Settings › Appearance lists them as "Huginn", first. The image makes the other names links (1.9 MB) and
  sets X11's default (`x-cursor-theme`, `cursor.theme`); updates draw them too and put files in place (7 MB), leaving
  links that are already there. The sign-in screen, the session, GTK (`gtk-cursor-theme-name`), the compositor and
  Settings now default to them. Anyone still on Breeze's (the old default) moves to Huginn's once, at sign-in
  (`huginn_look._huginn_pointers`, with X11 apps' `~/.icons/default`); another theme chosen in Settings stays.
- `breeze-cursor-theme` and `oxygen-cursor-theme` leave the image (`not-wanted.list`); Adwaita's and DMZ's stay to
  choose from.
- Tested: `pointers_test.py` (30): every name there, as links and as copies; X's own library (libXcursor) reads every
  one at every size, premultiplied, with the arrow's hotspot at its tip and the hand's at its fingertip; the busy
  orb's frames and delay; the update drawing and placing them, leaving links alone; the move from Breeze's (and not
  from Adwaita or an Oxygen theme still there). The compositor loaded them in the nested session without falling
  back (its pointer isn't in a screen grab there, being the host window's).

## App Store Qt apps: Huginn's look and the top bar's menus (2026-11-27)

A Qt app from Flathub runs on KDE's Flatpak runtime with its own Qt, so Huginn's Qt look (`qt/`) can't load into it.
That runtime does carry KDE's own platform theme, which takes its colours, fonts and widget style from kdeglobals and
hands menu bars over as dbusmenu. Huginn now works with that:

- **The look**: the system-wide Flatpak override (`/var/lib/flatpak/overrides/global`) sets
  `QT_QPA_PLATFORMTHEME=kde` (it already let them read `~/.config/kdeglobals`). `huginn_look.py` writes there, with
  the realm's colours, `widgetStyle=Huginn` and Huginn's fonts (fonts someone chose there are kept). Huginn's widget
  style reaches the sandbox as an extension Flatpak doesn't manage, `org.kde.KStyle.Huginn`
  (`/var/lib/flatpak/extension/org.kde.KStyle.Huginn/x86_64/<branch>/styles/`): the KDE runtime's own extension
  point for styles. It's built against the system's Qt 6.10 and needs only glibc 2.4 and GCC 12's C++ library, so it
  goes in for runtimes 6.10, 6.11 and 6.12 (a Qt plugin loads in a newer Qt, not an older one); apps on older
  runtimes get the colours and fonts but their own style. `build.sh` puts the copies in, and updates keep them the
  same as the style (`huginn_osupdate.kstyle_paths`). Their icons stay the runtime's.
- **The menus**: an app on KDE's theme exports its menu bar only while `com.canonical.AppMenu.Registrar` is on the
  bus, and says per window where it is through KDE's Wayland protocol `org_kde_kwin_appmenu`. The compositor now
  speaks it (`compositor/src/appmenu.rs`, the protocol file from plasma-wayland-protocols, MIT) and puts the address
  in its window list (`appMenu`, checked to be a sound bus name and path); the shell owns the registrar and reads
  the menu bar (`shell/huginn_appmenu.py`: GetLayout, AboutToShow for menus filled as they open, Event to do an item)
  into the same menu as every other app's, About, Settings and Quit where Huginn has them. The override lets
  sandboxed apps see the registrar.
- **X11 apps** that use the registrar the classic way (Electron and Chromium under XWayland, Qt apps on X11), which
  hide their own menu bar once it's there, register their window's number: the window list now carries X11 windows'
  numbers (`xid`), and a registration counts only for a window of the process that made it.
- Tested: `appmenu_test.py` (31) with a real Qt app handing its menu bar to the registrar on X11 (registration under
  its own name and process, the menus as read, doing items, greyed ones not, another app unable to unregister it,
  forgotten when it goes); `qt_look_test.py` (43: kdeglobals); the compositor's address check (`cargo test`). In the
  nested Wayland session: a Qt app on KDE's platform theme (the theme the Flatpak runtime carries, here from
  Ubuntu's package) loaded Huginn's style and Inter from kdeglobals, told the compositor where its menu bar is, and
  showed it in the top bar (picture checked), where choosing Large reached the app. **Not tried inside a real
  Flatpak**: Flathub can't be reached from here, so the extension being mounted and the override's effect are
  untested; nor with a real Electron app. The App Store's cards now say Flathub Qt apps keep their own icons rather
  than their own look; Ubuntu's package stays the default for Qt apps (it fits in fully).

## Phone's own link (2026-11-27)

Phone no longer needs KDE Connect's desktop program: `apps/huginn_phoned.py` speaks its protocol (version 8) itself,
so the free KDE Connect app on Android or iPhone (and GSConnect, and KDE Connect on other computers) pairs with Huginn
OS directly. It starts with the session (and by D-Bus when Phone asks): `org.huginn.Phone` at `/org/huginn/Phone`.

- **Finding each other**: a greeting by UDP on port 1716, to every network the computer is on (again when it joins
  a new one, and when Phone opens or you press Look again), and straight to paired phones' last addresses. A phone
  that isn't paired is greeted back so that it connects (then its certificate is seen before anything is trusted);
  a paired one is connected to.
- **Trust**: each side has its own certificate (an EC key in `~/.config/huginn/phone`, private to you); everything
  goes over TLS. Pairing shows the same 8-character code on both screens (KDE Connect's: both public keys and the
  request's time, hashed) and pins the phone's certificate; a device claiming a paired id with another certificate is
  refused, and so is any payload from one. Before pairing nothing it sends is acted on. A request from a clock more
  than 30 minutes out is refused with a reason; one not answered in 30 seconds runs out. Pair or Not Now from the
  notification or in Phone.
- **From the phone**: its battery (and a word when it runs low); calls to the island (Silence, a text back); its
  notifications in Huginn's, with their buttons and inline reply, cleared on one side when cleared on the other (what
  was already on the phone when it connected isn't shown again); files to Downloads (never over another file; one
  that stops short isn't kept); web addresses opened (anything else only copied); words and its clipboard copied;
  "ring my computer".
- **To the phone**: files, words, a web address, the clipboard, ping, ring it, silence a call, a text message.
- **Coming from KDE Connect**: the first time, a computer that had it brings its id, key and paired phones along, so
  phones paired before stay paired. `kdeconnect` is in not-wanted.list; on a system updated from before, it stays
  installed but nothing starts it.
- **The phone as a remote** (the app's Remote input and Presentation remote): its touchpad moves the pointer, taps
  click (double, right, middle, drag), two fingers scroll, and its keyboard types here, modifiers and special keys
  included, through the compositor's keys and mouse from afar (`org.huginn.Compositor`: `PointerBy`,
  `PointerButton`, `Scroll`, `Key`, `TypeText`; see Screen Sharing for how characters go in).
- **Music here, from the phone** (the app's Multimedia control): every MPRIS player by name, what's playing (title,
  artist, album, length, where), play/pause/next/previous/stop, seek and a place in the song, volume, repeat and
  shuffle; the cover, when it's a file here, and only the file the player says is its cover. Changes reach the phone
  as they happen.
- **Not carried over yet**: browsing the phone's files, whole text conversations, running commands.
- Tested: `phone_test.py` (98) against a stand-in phone written from the protocol (TLS the other way round, pairing
  both ways, payloads on ports of their own, a wrong certificate, a clock out, the timeout), a second copy of the link
  (a paired computer, found by its greeting and connected to), KDE Connect's files coming along, the remote's and the
  media controls' packets, and the D-Bus service with its signals, against stand-ins for the compositor's keys and
  mouse from afar and for a music player; `phone_real_check.py` (22, as root) against **KDE Connect's own daemon** (`kdeconnectd` 25.12, as
  Ubuntu ships it) across two network namespaces: they find each other, pair both ways with the same code, ping,
  words and a file each way, ring, reconnect both ways round, and unpair. **Not tried with a real phone.**

## Not yet our own

The goal is a desktop that is Huginn's from the first screen to the last. Where it stands:
- **Ours:** the boot screen, sign-in, lock screen (`/usr/share/huginn-os/lock/Lock.qml`, in both sessions), the
  installer, the shell (top bar, dock, launcher, control centre, widgets), the session daemon that replaced Plasma's
  background services (notifications, power, the hardware keys, Wi‑Fi passwords, Bluetooth pairing), and every app.
- **The desktop portal is ours** for nearly everything apps ask the desktop (`huginn-portals.conf`):
  - Open and Save (`apps/huginn_portal.py`): remembers the view, the sort and each app's last folder.
  - Screenshots for apps: the screen holds still, drag the part to share or take it all; a quiet screenshot first
    asks "Allow …?" once. Colour picking: the screen holds still with a magnifier (`apps/huginn_portal_ask.py`).
  - "Allow <app> to …?" (camera, screenshots, running in the background…) and **Open With**.
  - Keeping the screen on or the computer awake while an app asks (a film, a call, a game): the screen through the
    session daemon (`org.freedesktop.ScreenSaver`), sleep through logind, let go when the app is done; and App Store
    apps asking to start at sign-in (an entry in `~/.config/autostart` that Startup Apps lists)
    (`apps/huginn_portal_more.py`).
  - Settings apps read: dark or light, the realm's accent, contrast, less motion, fonts (`apps/huginn_portal_settings.py`,
    a small resident process, so a change reaches every app at once). GTK's settings come after Huginn's.
  - **Screen sharing and recording** (PipeWire): xdg-desktop-portal-wlr, from Huginn's compositor.
  - What's left goes to **GTK's portal** (printing, email, your name and picture, web apps added to the start menu).
    KDE's portal is gone (2026-11-27), and with it the wrapper that started it in Huginn's session.
- **Qt apps that aren't Huginn's** wear Huginn's own Qt look (`qt/`, `QT_QPA_PLATFORMTHEME=huginn`; see "Huginn's
  own Qt look, and every app's menus in the top bar" above): the realm's colours, the icon theme chosen in Settings,
  Inter, the portal's Open and Save (Huginn's own), and their menu bars in the top bar. KDE's integration
  (plasma-integration), KIO's extras, KDE's command-line tools, qt6ct and Kvantum are gone, and the session calls
  itself `Huginn` alone (it was `Huginn:KDE`, so Qt and other apps took it for KDE).
- **Everyone else's apps wear the realm** (`apps/huginn_look.py`, run by the shell at sign-in and on every change):
  Qt apps get Huginn's own Qt look in the realm's colours (`~/.config/huginn/qt.conf`, followed by open apps at
  once), and apps built on KDE's libraries (from the App Store) the realm's colours in kdeglobals. GTK 3 apps get
  Huginn's own theme (`/usr/share/themes/Huginn`: Adwaita's drawing, which GTK carries, with Huginn's shapes
  (`shapes.css`) and Huginn's colours on every surface, control and selection; the realm's and mode's colours come from `~/.config/gtk-3.0/colors.css`, generated
  as `Huginn<Realm><Mode>-gtk3.css`, and a copy in `~/.local/share/themes` lets App Store apps wear it too), and
  libadwaita apps its named colours. Breeze's Qt style and Breeze-GTK are gone (2026-11-27); Breeze's icons (under
  Huginn's) and pointers stay, as artwork. Inter is the font everywhere. Icons are Huginn's own theme (see "Icons and looks"); Papirus is gone.
- **Nothing of KDE's is left** (2026-11-28): the shell's windows are layers through Huginn's own module
  (`org.huginn.layershell`, see "Zero KDE" above), the pointers are Huginn's own, and the icon theme answers every
  name itself, so Breeze's artwork is gone too.
- **The compositor**: being replaced with Huginn's own, in Rust on Smithay (see "Huginn's own compositor" below): it
  is now the session **"Huginn OS (own compositor, preview)"**. The earlier preview in Python
  (`shell/huginn_compositor.py`, `shell/qml/Compositor.qml`, inside cage) is what the notes below describe; it stays
  for `huginn_shell.py --compositor` until the Rust one has caught up with it.
  - **X11 apps** open as windows of their own through xwayland-satellite (built with a small patch:
    `scripts/build-xwayland-satellite.sh`, `patches/xwayland-satellite/`; no longer put in the image, since the new
    compositor has XWayland built in).
  - **Frosted glass**: the bar, dock, launcher and control centre blur what's behind them, desktop cards the wallpaper
    only — when a GPU draws the scene (a VM without one gets plain glass).
  - **Several screens**: cage spans them; the bar, dock and panels stay on the main one, windows open on the screen
    of the window in front, and Maximise fills the screen a window is on.
  - **KWin stays the default** until the preview has been used on real computers. A few apps that need newer Wayland
    protocol versions than Qt's compositor offers (the foot terminal) still won't start in it.
- **In the KWin session** the top bar and control centre now show the real computer: the app in front and its menu
  (Help, Minimise, Close Window — told by a small KWin script, `huginnactive`), battery, Wi‑Fi or wired, Bluetooth,
  Do Not Disturb, night light, brightness and volume, and the notifications that came, with Clear. The dock brings a
  running app's window forward instead of starting another.

## Apps handing things to each other

- **Files → Mail**: right-click files → "Send by Mail" starts a message with them attached.
- **Anything → Mail**: an email link (`mailto:` with to, cc, subject, body, attach) opens a draft. Only one Mail runs:
  a second start hands its link to the open one and leaves. A link can only attach ordinary files in your home
  folder, never hidden files, keys, system files or folders, and nothing is ever sent without you pressing Send.
- **Mail → Contacts**: the person button beside a sender adds them; a contact card (.vcf) in a message says "Add to
  Contacts" instead of "Save".
- **Mail → Calendar**: an invitation (.ics) in a message says "Add to Calendar"; Calendar also opens .ics files from
  Files or the browser. Times are converted to this computer's time zone.
- **Invitations**: a message carrying one shows what, when, where and who from, with Accept, Maybe and Decline. The
  answer goes to the organiser in the form calendar programs understand (an iTIP reply); Accept and Maybe also put
  the event in Calendar. A newer version of an invitation updates the event in place; a cancellation offers
  "Remove from Calendar" (a whole event, or one day of a series); one moved day of a series moves just that day.
  Sending your own: the envelope button on an event in Calendar starts a message in Mail that goes out as a real
  invitation to everyone in To and Cc, and their answers read as "Ada accepted …". Not yet: Calendar keeping a
  list of who has answered, and sending an update or cancellation to guests when you change or delete the event.
- **Repeating events** in Calendar: daily, weekly, monthly, yearly, when adding one and from calendar files (with
  end date, count, weekdays and skipped days), plus every weekday, "the last Friday of the month", "the 15th and
  the last day", "the fourth Thursday of November". One day of a series can be skipped; the bin removes the series.
  Only patterns that pick the n-th of a set or go by week number still come in once, on their first day.
- **Photos, Notes, Documents → Mail**: a "Send by Mail" button. A photo or document goes as an attachment; a note
  goes as the words of the message, its first line as the subject.
- **Dock badge**: the Mail tile shows how many inbox messages are unread. Any app can show a number the same way (a
  small file in `$XDG_RUNTIME_DIR/huginn/badges/`). Closing Mail's window leaves it running without one, so it keeps
  checking, notifying and updating the badge; the session also starts it that way at login when there is an account
  (`huginn_app.py mail --background`). Ctrl+Q quits it; "Check when closed" in Accounts turns all of this off. After a
  login it can't check until the vault is unlocked once, in Mail, Passwords or the browser.
- **Mail, further**: conversations (replies gathered into one row, with the others a click away; a switch in
  Accounts turns it off), a signature per account, and an Outbox: a message written offline waits there and is sent
  when the server answers, while a refusal (wrong address, sign-in) is still told straight away. If the line drops
  after a message has started going out, Mail can't know whether it arrived, so it never resends by itself: it says
  so, and a queued message is held in the Outbox with "Send Anyway" and "Don't Send".
- Calendar and Contacts can be open in two windows (or get a hand-over while open) without one undoing the other.
- Tested with 22 + 33 checks here (`mailto` parsing and its attachment rules, the single-Mail hand-over, calendar files,
  repeats, sharing, badges, two windows at once) and about 40 more in Mail's own (invitations both ways, conversations, signatures, Outbox, dropped connections, staying on). Not tested on a real desktop: the windows actually coming to the front.

## Mail sign-in: registering Huginn with Google and Microsoft

Google and Microsoft no longer take an ordinary password from a mail app. They want the person to sign in on the
provider's own web page, which then hands the app a token good for mail and nothing else. For that the app has to be
registered with the provider, and the registration belongs to whoever ships the app: it can't be done by this kit.
Until it is, Gmail still works with an app password, and Outlook.com, Hotmail and Live can't be added at all.

1. **Google**: Google Cloud console → new project → enable the Gmail API → OAuth consent screen (External) with the
   scope `https://mail.google.com/` → Credentials → OAuth client ID, type "Desktop app". That scope is a "restricted"
   one: while the app is in testing only the test users you list can sign in (and Google expires their sign-in
   after seven days); opening it to everyone needs Google's verification and a security assessment.
2. **Microsoft**: Entra admin centre → App registrations → New, for "accounts in any organizational directory and
   personal Microsoft accounts" → Authentication → add "Mobile and desktop applications" with the redirect
   `http://localhost` → API permissions (delegated): `IMAP.AccessAsUser.All`, `SMTP.Send`, `offline_access`. No secret.
3. Put the ids in `/etc/huginn/mail-oauth.json` (everyone on the computer) or `~/.config/huginn/mail-oauth.json`:
   `{"google": {"client_id": "…", "client_secret": "…"}, "microsoft": {"client_id": "…"}}`. Google issues desktop
   apps a "secret" that it doesn't treat as secret; to ship the ids in the image, add the file under
   `config/includes.chroot/etc/huginn/`.

Mail then shows "Sign in with Google / Microsoft", opens the page in the browser, and waits on `127.0.0.1` for the
one-time code. Known wrinkle: some newly made personal Outlook.com mailboxes refuse sending over SMTP even with a
valid token; Mail keeps such an account for reading and says that sending was refused.

Tested against stand-ins on localhost (a token-only IMAP/SMTP server and a small sign-in service): the whole flow,
a refused sign-in, a forged answer, renewal, rotated tokens, a withdrawn sign-in and signing in again. Not tested
against Google or Microsoft themselves, which needs the registrations above.

## Tested in a VM (2026-11-11)

Run on a Windows host in VirtualBox 7.2, inside a Kubuntu 26.04.1 live session and then from the built ISO.

- `scripts/build.sh` builds a 2.1 GB ISO end to end (about 5 minutes on 6 cores, lz4).
- The ISO boots (BIOS) straight into the Huginn session; the shell, dock and Welcome tour appear.
- All 20 apps start on Qt 6.10.2 / KWin Wayland.

Known gaps: `snapshot.ubuntu.com` was unreachable from the test VM, so that ISO came from the live archive
(set `SNAPSHOT=""` to do the same); UEFI boot, installing to disk, Flatpak installs and media playback are untested.

## Tested in a VM (2026-11-15): the whole path, and every app

QEMU without KVM (2 CPUs, software drawing), from the ISO this kit builds, with an empty 32 GB disk:

- **Boot**: GRUB, then Plymouth's Huginn screen; the installation drive signs in to the Huginn session by itself and
  the installer opens over the desktop.
- **Installing** through the installer's own windows: language, keyboard, network, disk (erase), you, time zone,
  summary, Erase and Install; it copied, set up and finished with "Huginn OS is ready".
- **The installed system**: Huginn's sign-in screen (now on Wayland), signing in, the arrival, the desktop, the lock
  screen after idle and with Super+L in both sessions (wrong password, then the right one), Open and Save windows
  through the portal, and the preview session (cage + Huginn's compositor) with apps in it.
- **Every app** started on the image's own Python 3.14 and Qt 6.10 (inside the build chroot) and checked for QML and
  Python errors; idle CPU measured at 0–0.1%.

Fixed along the way:

- The browser's install step replaced `/usr/share/huginn`, deleting the live wallpapers and the lock screen with it:
  they now live in `/usr/share/huginn-os/`.
- The installation drive signed in to Plasma's session (casper picks it): `huginn-live-session.service` points it at
  Huginn's.
- The sign-in screen needed an X server that isn't installed: SDDM now runs its greeter on Wayland (KWin).
- Everything asking for the font "Inter" got Noto Sans (the image has "Inter Variable"): a fontconfig alias.
- KDE's screen locker (Plasma 6.6) takes its lock screen from a Plasma *shell* package, not the look-and-feel one,
  so Huginn's lock showed KDE's emergency fallback: it's now `/usr/share/plasma/shells/org.huginn.desktop`. It also
  quits straight after a right password, and recovers if a password arrives while an old question is pending.
- The preview session's cage aborted when the compositor asked for full screen before its first frame; it no longer
  asks (cage fills the screen anyway), and windows bigger than a small screen are asked to fit.
- The file chooser answers the portal at once (and opens its window once the compositor is listening): a slow start
  made the portal give up on it for the whole session.
- The live wallpaper settles on its still when drawing is slow (software drawing, most VMs), which kept the arrival,
  the sign-in and lock screens from responding.
- The desktop's cards showed made-up weather, trackers and events: they now read Weather, Privacy Report, Calendar
  and Reminders, with an empty state that says how to fill each.
- The preview session sorted first at the sign-in screen and became the default: renamed so "Huginn" stays first.
- Smaller: the installer looked for Wi‑Fi on its window's thread (it froze for up to 25 s) and said "Looking for
  Wi‑Fi networks…" for ever on computers without Wi‑Fi; "Use the free space" was offered on an empty disk; Tempo
  needed SciPy; Shortcuts had a QML warning; unused imports across the apps; Scan's "Look Again" wasn't a button;
  "Welcome back" greeted someone signing in for the first time.

## Tested (2026-11-15, second round): the real top bar, the portal, the compositor's extras, other apps' look

Every suite again on the new pieces, plus the ISO in QEMU (no KVM, software drawing):

- **The KWin session** (KWin on a virtual screen in the image, and the ISO): KWin's script tells the top bar which app
  is in front; Minimise from its menu and the dock bringing the window back; a restarted shell asks KWin itself. In
  the VM the top bar named the installer, Screenshot and Terminal as they came forward, and the control centre showed
  the wired connection, night light, sound and an empty notification list.
- **The portal** through the real xdg-desktop-portal (1.18 in a container, 1.21 in the image): settings (dark, accent,
  GTK theme, a change reaching apps at once), "Allow … to Take Screenshots?" then quiet screenshots, a dragged part,
  Escape, the colour picker with its magnifier, Access with choices, Open With with UpdateChoices and the app giving up
  (26 checks); Open and Save still pass (22). In the VM: the "Allow" card for the Screenshot app, a screenshot taken
  through KWin, nothing left in Pictures, and screen sharing offered (it wasn't before).
- **The compositor** (32 checks, and 13 more): two screens (bar and dock on the main one, Maximise on the second
  screen fills it and stays there), an X11 app with its island, frosted glass, the launcher's Enter and Escape.
- **Other apps' look**: a plain Qt app came up in Huginn's Kvantum style, the realm's colours and Inter with nothing
  set by hand; GTK 3 apps in Breeze with Huginn's colours (screenshots in two realms).
- **Headless**: `scripts/ci-smoke.py` opens all 54 apps and the shell with no screen: 54 of 54 fine.

Fixed along the way:

- **Screen sharing was missing in Huginn's session**: KDE's portal backend only offers it (and screenshots, global
  shortcuts) when `XDG_CURRENT_DESKTOP` is exactly `KDE`, and KWin only lets it in when KWin knows the installed apps
  (`XDG_MENU_PREFIX=plasma-`). Both are set now.
- **The home folders weren't made** in Huginn's session (other desktops run `xdg-user-dirs-update` from their autostart
  folder, which this session doesn't): no Pictures, Documents or Downloads on a first sign-in. The session makes them.
- **Five programs turned GLib's loop by hand** from a Qt timer although Ubuntu's Qt already runs it: Qt's events ran
  inside Qt's events, a window could be drawn in the middle of drawing another, and in the VM the desktop sometimes
  stayed at the arrival's first picture. Removed; the shell also has a safety net that ends the arrival after a few
  seconds and maps again any surface Qt has stopped drawing.
- **The apps and the shell are compiled at build time**: users can't write next to them, so every start compiled
  them again (seconds per sign-in on a slow computer).
- **The launcher** didn't close after opening an app, and Enter did nothing: Enter now opens the first app found, a
  click or Enter closes it, and so does Escape.
- The look for other apps is put in place a few seconds after sign-in (it makes KWin and KDE's apps reload), and the
  build leaves no stray folders under `/home`.
- Still slow in a VM without a graphics card: KWin draws with the CPU, so signing in takes a minute or two there and
  animations stutter. A real computer with a GPU doesn't have that.

## Tested on a real PC (2026-11-15): what changed

Booted from USB on a desktop (AMD Radeon RX 9070 XT, Ethernet and Wi‑Fi, two and three monitors). What it found,
and what changed:

- **The start menu, rebuilt** (Super). Islands over the dock: a greeting and the app search on top; in the middle the
  groups, Recent and every app, scrolling, lit in the colour of the app under the pointer; below, you and Lock, Sleep,
  Restart, Shut Down, Sign Out (the last three ask once more). It grows out of the dock's orb as the realm's light
  sweeps up through the glass and each app appears as it passes; closing pulls it back into the orb (Reduce Motion: a
  fade). Tab hands what you typed to Search everything.
- **Search everything** (Super+Space, or the magnifier in the top bar): a bar in the middle of the screen and results
  as islands: the top hit big (a picture shows itself), then apps, files, Settings pages and Huginn's open tabs in a
  fixed order, and the web always last. Before you type: pick up where you left off (recent files, paused music),
  suggested apps and quick actions. Sums, units and temperatures are worked out on the computer. Nothing typed
  leaves it unless you choose "Search the web".
- **Each app's own island** (right-click, a long press, or the Menu key / Shift+F10), the same in the start menu, the
  dock and Search: its recent files (the desktop's shared recent list, which Huginn's apps now write to), its own
  actions (New Window, New Private Window…), Keep in the dock (now remembered) and Uninstall for App Store apps.
- **Installing beside Windows.** The installer offered only "erase" or existing free space; now it can shrink
  Windows' partition (ntfsresize, after asking it first whether it can: Fast Startup, a pending disk check and
  BitLocker are explained in words), with a slider for how much room Huginn OS gets. A USB drive the live session had
  opened is closed first instead of refused, and an install on a USB drive puts its boot files only on that drive,
  leaving the computer's boot list and Windows alone.
- **Screenshots.** KWin hands pictures of the screen only to programs it knows by their executable, and Huginn's apps
  are Python; a small native helper (native/huginn-grab.c, built into /usr/libexec/huginn) is the one it knows now.
  The Screenshot app falls back to it and says why if a picture still fails (~/.cache/huginn/screenshot.log). Print
  saves the whole screen to Pictures › Screenshots at once; Shift+Print and Super+Shift+S open Screenshot.
- **The third monitor was black**: the wallpaper was drawn on one screen only. Every screen has its own now (and a
  screen plugged in later gets one).
- **Animations.** KWin's window effects are on explicitly (open/close, minimise, popups); the start menu, Search, the
  control centre and app islands move instead of popping.
- **The App Store queues** a second install (or removal) instead of refusing it, and store apps wear Huginn's look:
  a system-wide Flatpak override lets them read the GTK, Kvantum and KDE colour settings, Huginn's Kvantum theme is
  copied where they can see it, and the matching style extensions come along with an app.
- **Every window has rounded corners**, other apps' too: KDE-Rounded-Corners (a KWin effect, GPL-3.0) is built into
  the image against its KWin, at Huginn's window radius.
- **The control centre** shows the Wi‑Fi network you're on even while Ethernet carries the internet.
- **Huginn's welcome tour** counts as shown only once it has been on screen, so a first start that ends early (Huginn
  restarting itself to finish setting up) no longer skips it.

## The live island (2026-11-15)

Worked out with mockups (bubbles for more than one thing, it opens when you point at it, screen sharing treated like the
camera and microphone, and the two-players rule), then built:

- **What it hears about** (`shell/huginn_island.py`): anything with the standard media controls (MPRIS: Huginn's
  Music, Podcasts and Media Player now publish them; the Huginn browser and Spotify-like apps already do), apps that
  report over `org.huginn.Live` on the session bus (`apps/huginn_live.py`: Clock's timer, App Store installs,
  Screenshot's recording), the Privacy Report's watcher (screen, camera, microphone), files arriving in Downloads,
  Calendar events starting within 10 minutes, and calls on your phone (Phone's link, `org.huginn.Phone`).
- **The rules**: one island for the most important thing (a call, a timer or alarm going off, something playing, a
  timer counting down, an event, downloads and installs); up to two more as round bubbles beside it, a "+N" when
  there's more; clicking a bubble or scrolling swaps it in. The screen, camera and microphone aren't in that order:
  each says so in the island for 4 seconds, then stays as a bubble (and a dot in the top bar) for as long as it's on,
  never bumped and not counted. Two things playing: the one whose window isn't in front wins, else the newest.
- **The island itself** (`LiveIsland.qml`): grows out of the dock's end and resizes as what it shows changes (the old
  content fades as the new one comes in); bubbles pop in and out and slide. Point at it for 0.3 s and it opens
  (`LivePanel.qml`): a full player with the cover, a scrubber you can drag and the transport; a timer's ring with
  +1 min / Pause / Cancel; a call with its replies; an event with Join; installs with their progress; who is using the
  screen, camera or microphone; and below, everything else going on. Calls and alarms open it by themselves. The
  play/pause key works on whatever it shows (the session daemon asks the island first). All of it follows Reduce
  Motion.
- **Calls on your phone** (the KDE Connect app on it): the computer can't answer or decline a phone call, so the island offers Silence,
  quick text replies and Phone. Apps that can answer (a calling app reporting `kind: "call"` with Answer/Decline) get
  those buttons.
- Tested: the rules on their own; a real session bus with two player processes and a reporting app (what wins, the
  buttons reaching the apps, two players and the window in front, the media key, the screen shared and stopped,
  apps quitting); Clock's timer driven from the island (start, pause, +1 min, resume, cancel); KWin nested on X11
  with a player and a ringing call (the island opens by itself); both compositor suites; every app in the smoke test.

## Huginn's own compositor, round 1 (2026-11-15)

KWin was holding the design back (glass, islands, the dock's animations, phone pairing), so Huginn gets a compositor of
its own: `compositor/`, in Rust, built on [Smithay](https://github.com/Smithay/smithay) (pinned to a commit of its main
branch; it started as a copy of Smithay's example compositor, Anvil, MIT: `LICENSE-Smithay.txt`). It's done in rounds:
1. **The core** (this round): drawing on the GPU, inputs, windows, X11 apps, locking, and everything the shell and
   the session daemon already asked of a compositor.
2. **Huginn's look**: glass and blur, rounded corners, islands, the dock's Ring and streak, snapping (done:
   see "The desktop, round 2" and "Huginn's compositor, round 2").
3. **What KWin did besides**: screen sharing and screenshots for apps, screen and input settings, night light,
   accessibility.
4. **The default**: it becomes the "Huginn" session and KWin goes.

What round 1 does:
- **Drawing**: on the GPU through DRM/KMS (with a nested window for development: `huginn-compositor --winit`).
  A game or video filling the screen goes straight to it (direct scanout), and FreeSync/adaptive sync turns on for it
  on screens that have it. X11 apps through XWayland, built in.
- **The session** (`/usr/bin/huginn-session-preview`): `huginn-compositor -- /usr/libexec/huginn-session-apps`: it
  starts the session services and the shell once it's listening (with `WAYLAND_DISPLAY` and `DISPLAY` set), and ends
  when the shell does. The keyboard layout is the system's (`/etc/default/keyboard`).
- **Windows**: a new window opens centred in the space the bar and dock leave, a little offset from one already there,
  and gets the keyboard; when one closes, the one under it does. Super+drag moves a window; Super+Up / Super+Down
  fill the screen / hide; Alt+F4 closes; Alt+Tab and Alt+Shift+Tab go through them.
- **The shell**: it hears which window is in front (`org.huginn.Shell.Active`), Super on its own (the launcher),
  Super+Space (search) and Print / Shift+Print / Super+Shift+S (the picture itself comes in round 3); the dock brings a running app forward and the top
  bar's app menu minimises and closes through the compositor (`org.huginn.Compositor`: `ActivateApp`,
  `WindowAction`, `Windows`), with KWin's scripts still used in the KWin session. The hardware keys (volume,
  brightness, media, power) go to the session daemon.
- **Locking** (`shell/huginn_locker.py`, `shell/qml/Locker.qml`): Super+L, the session daemon's timers, logind
  (`loginctl lock-session`, the lid) and going to sleep lock. The compositor starts the lock screen with a connection
  made only for it; while locked it draws nothing else and sends the keyboard and mouse nowhere else. The lock screen
  is the same `Lock.qml` as the KWin session's, the password checked through PAM; it unlocks by exiting with success,
  and if it crashes it's started again, so a broken lock screen never unlocks. `loginctl unlock-sessions` (from a text
  console) unlocks too.
- **Idle and the screen**: `IdleTime`, `Lock`, `Blank` and `Locked` as the session daemon already used them; a video
  that asks the screen to stay on (idle-inhibit) does; the screen-off timer switches the screens off (DPMS) and any
  key or movement brings them back.
- **Not yet** (rounds 2 and 3): the glass and corners, title bars for other apps (X11 apps get a plain bar for now),
  a visible Alt+Tab switcher, snapping, screenshots and screen sharing for apps, and per-screen settings.
- **Computers without a GPU driver** (a virtual machine without 3D, "safe graphics", a card Mesa doesn't know): it
  draws in software instead of refusing to start, as KWin does.
- **The installation drive's session**: its account has no password, so nothing locks it by itself any more (in
  either session), and the lock screen there takes an empty password.
- Tested nested on X11 (`--winit`, the software renderer) with the shell and apps: the bar, dock, widgets and
  launcher; launching from the launcher; the dock bringing an app forward; minimise and close from D-Bus and the keys;
  Alt+Tab; focus after closing; an X11 app; locking, a wrong password, the right one (a test password set in a
  throwaway copy of the image), and the lock screen being killed and coming back.
- Tested on DRM in a VM (QEMU without KVM or 3D, from the built ISO, started from a text console): the screen, the
  keyboard and mouse, the shell and the installer, Super and the launcher, locking with Super+L and unlocking with
  `loginctl unlock-sessions`, switching consoles and back. Found and fixed there: no GPU driver made it stop, and it
  kept trying to draw while on another console. Seen then in that VM (where the shell took minutes to start): the
  bar, dock and widgets stayed hidden until the mouse moved or a key was pressed. Checked again with the 2026-11-16
  ISO, touching nothing: they come by themselves in both sessions, just slowly under emulation (about five minutes).

## The desktop, round 2 (2026-11-15): the dock, Today, menus, the Overview, the tour

Everything chosen on the design canvas (the dock, Downloads, Today, app menus, the Overview, notifications, motion,
Settings and the welcome tour) is built, and Huginn's compositor got its second round (snapping, spaces, the
Overview, windows folding into the dock). The KWin session does what KWin allows (its scripts in
`config/overlay/usr/share/kwin-wayland/scripts/huginnactive`); the preview session does all of it.

- **The dock** (`shell/qml/Dock.qml`, `AppWindows.qml`): a bar under an app for each window (up to three), the Ring
  (a light in the app's colour round its tile while it starts), clicking the app in front hides it (a ring spreads
  round its tile) and again brings it back, an app's windows as an island (pointing or clicking), middle-click for a
  new window, scrolling through them, files dropped on an app. Size, hiding style and the rest: Settings.
- **Stacks** (`shell/huginn_stacks.py`, `StackIsland.qml`, `FileArt.qml`): Downloads as a pile at the end of the apps
  (a badge while something's arriving, a file flying in when it lands), opening as a list or grid; open, show in
  Files, copy, rename, move to the Bin, drag out. Any folder dropped on the end of the dock becomes a stack
  (`~/.config/huginn-shell/stacks.json`).
- **Today** (`shell/huginn_today.py`, `TodayIslands.qml`): the date in the bar or Super+T: the month, weather, what's
  coming and clocks as islands. Typing adds an event or reminder, read from plain words (`parse()`, with a preview);
  `~/.config/huginn-shell/today.json` keeps which islands and clocks.
- **App menus** (`apps/huginn_menu.py`, `AppMenuIsland.qml`): each Huginn app tells the shell its menus over D-Bus
  (`org.huginn.App.p<pid>`: `Menus`, `Trigger`), and the bar shows them as the One menu: search, About and Settings
  at the top, the groups opening to the side, Open Recent cascading. Only what the app can actually do is listed.
  Other apps get a basic menu (hide, close, quit). "A row of menus" puts the groups along the bar instead. Alt on its
  own opens it (KWin: a modifier-only shortcut in `kwinrc`; the compositor: Alt pressed and let go alone).
- **The Overview and spaces** (`compositor/src/wm.rs`, `OverviewOverlay.qml`): Super+Tab or three fingers up:
  the compositor glides the windows apart into a grid (and dims the rest), the shell draws the names and the spaces
  strip over them. Spaces: add, rename, remove, reorder, drag a window onto one; Super+Ctrl+←/→, Super+1–9,
  Super+Shift+←/→ (taking the window), three fingers left/right; the space's name shows for a moment.
- **Snapping** (`wm.rs`, `SnapGlass.qml`, the fill button in `apps/qml/GlassWindow.qml`): drag to an edge or corner
  (lit glass shows where it'll go), Super+arrows through halves, thirds and two-thirds, Snap Assist offering the other
  windows for the other half, the fill button's layouts island. Snapped pairs come forward together.
- **Hiding into the dock**: the window folds into its app's tile with light (drop and ring, line, or comet; the
  shell tells the compositor where the tiles are, `DockLayout`), and comes back out as a line.
- **Alt+Tab**: the compositor reports the order and the pick (`Switcher`), the shell draws the island.
- **Notifications** (`apps/huginn_sessiond.py`, `SessionUi.qml`): bloom from the top right with the app's colour once
  round the edge, piles per app (three at most on screen), inline replies (`inline-reply`), a ghost when one leaves;
  they wait while something fills the screen or it's being shared, except calls and alarms.
- **Motion in apps** (`apps/qml/GrowFrom.qml`, `MotionList.qml`, `Wash.qml`, `Shimmer.qml`, `Pressable.qml`,
  `Toggle.qml`): opening something grows out of what you clicked (or slides in, if picked in Settings); Photos uses it
  first. Reduce Motion turns them into short fades.
- **Settings › Desktop & Dock** (`apps/qml/SetDesktop.qml`, `apps/huginn_deskprefs.py`; was "Top Bar & Dock"): one
  page with a live preview that plays the choice you point at: dock size, hiding style, clicking hides, stacks, the
  top bar, Today's islands and clocks, snapping, the Overview's opening (glide, or glide with light), the hot corner,
  spaces on every screen, and how things open in apps. The shell follows changes as they're made.
- **The welcome tour** (`shell/huginn_tour.py`, `TourHost.qml`; the Welcome app now only asks the shell to play it):
  two full-screen pages (hello; light or dark and the realm), then an island walks the real desktop, led by a line of
  light: the dock, the date and Today, the app's One menu, snapping, the Overview, each with a "Try it" that moves on
  by itself when done. Once per account at first sign-in; again from Welcome or Help. After an update that brings
  something new (`/usr/share/huginn-os/version`), a short "What's new" tour shows just that.
- Tested nested (`--winit`) with the shell, Files, Writer, Photos and the session daemon: the dock (hiding, the
  windows island, the Ring, size), Downloads, Today (typing to add), the One menu (from Writer's bus, search, Alt
  alone), the tour (pages, realm changing live, the line of light, Try it moving on), the Overview, spaces, hiding
  into the dock, Super+arrows, Super+drag with the lit preview, Snap Assist (and it going away with Alt+Tab), the fill
  button's layouts, Alt+Tab, notifications piling, Photos growing a picture out of its tile, and the Settings page.
  Not testable here: the KWin paths (no KWin in the test root). Still open: dragging the line between two snapped
  windows to size both, live thumbnails in the windows island, and pausing a download from the stack.

## Huginn's compositor, round 2: the look (2026-11-15)

The second half of round 2 (the first half, snapping, spaces and the Overview, is in "The desktop, round 2"):
Huginn's compositor now draws the look itself (`compositor/src/look.rs`). Everything is GLES shaders, compiled
once per GPU; if a GPU can't compile them, windows are drawn plain as before.

- **Shadows**: a soft shadow under every window (the Gaussian of a rounded box, worked out in the shader, nothing
  drawn under the window itself), deeper under the window in front. None for maximised or full-screen windows.
- **Rounded corners**: every window is cut to a 14-pixel rounded outline (the same as Huginn's own windows draw),
  while its own texture is drawn. The outline is worked out where the window is actually drawn, so it holds while
  windows move and scale in the Overview or fold into the dock. Rounded windows can't go straight to the screen, so
  a full-screen game or video (not rounded) still does.
- **Frosted glass**: the shell's glass surfaces (the bar, the dock, Today, menus, the launcher, Search, the control
  centre, notifications, the switcher…, by their layer names) are drawn over a blur of what's behind them. Just
  before one is drawn, what's already on screen under it is copied at half size, blurred (dual Kawase, down to a
  sixteenth and back) and shows through the glass's translucent parts only, so shadows and soft edges stay clear.
  It's only redone when what's behind changes. Reduce Transparency and High Contrast turn it off (the shell says so
  with the dock's layout).
- **Title islands for other apps**: apps that don't draw their own title bar (X11 apps, and Wayland apps asking for
  one) get Huginn's: an island across the top with the three lights at the left (close, minimise, fill; grey
  when the window isn't in front, a mark on the one under the pointer) and the window's title in Inter, cut with an
  ellipsis. Drag it to move the window. X11 windows are now told where they really are after a move, so their
  menus open in the right place.
- Every layer, window and the dim are now drawn by Huginn's own scene code instead of Smithay's, so the frost can
  wrap the shell's surfaces.
- Tested nested (`--winit`, llvmpipe): shadows, corners (also while moving and in the Overview), the frost (Today
  over a document, against the same with the frost off), an X11 app's title island, its lights, moving it. And on
  DRM in a VM (QEMU without KVM, from the built ISO): the preview session draws the desktop with rounded windows and
  the shell's glass, and the bar and dock come up on their own (the KWin session too).

Also fixed: the start screens of Writer, Sheets, Slides, Notes, Documents and Archives sat right of centre (centred
beside the side island, which is short when there's nothing in it). They're centred in the window now, and only move
over when the side island would reach them (`GlassWindow.middleX`).

## Huginn's compositor, round 3: the computer's own settings (2026-11-15)

- **Pictures of the screen.** Print, Shift+Print, the Screenshot app and apps asking through the portal now work on
  Huginn's own compositor, not just under KWin: it answers `org.huginn.Compositor.Capture` with a picture of each
  screen and where it sits, and `huginn_capture.py` puts them together (`compositor/src/capture.rs`).
- **Screen sharing and recording for apps** (video calls, OBS, the browser): the compositor speaks
  ext-image-copy-capture, and xdg-desktop-portal-wlr turns that into a PipeWire stream. The own-compositor session
  says `XDG_CURRENT_DESKTOP=Huginn-Own:Huginn:KDE`, so the portal reads `huginn-own-portals.conf`, which sends
  screen sharing there. With more than one screen, Huginn asks which one to share (`apps/huginn_pick_screen.py`, the portal's chooser).
- **Settings › Displays on Huginn's own compositor**: resolution, refresh rate, size of things (scale), rotation and
  where each screen sits. The compositor lists its screens on the bus in kscreen-doctor's JSON and takes the same
  changes (`displays.rs`), so Settings speaks to it as it does to KWin. Each screen's settings are kept in
  `~/.config/huginn/displays.json` by make, model and serial number, and come back when it's plugged in again.
  Turning a screen off keeps it dark and out of the desktop until it's turned on again (or plugged in again); the
  main screen, where the top bar and dock go, is kept in the same file for the shell.
- **Settings › Keyboard & Mouse** there too: keyboard layouts and options and key repeat come from the files KWin
  reads (kxkbrc, kcminputrc), read again when Settings changes them; mice and touchpads (tap to click, natural
  scrolling, left-handed, speed, ignore while typing) are listed and changed over the bus and kept by device name in
  `~/.config/huginn/input.json` (`input.rs`).
- **Accessibility** there too (`access.rs`, from the settings KWin and KAccess read): colour filters for colour
  blindness through each screen's colour matrix (where the graphics card has one), inverted colours through its
  gamma, sticky, bounce and slow keys, mouse keys (the number pad moves the pointer, 5 clicks), zoom (Super+= and
  Super+-, Super+0 for the whole screen again; what's under the pointer stays put), the on-screen keyboard
  (Squeekboard), and Reduce Motion (no sliding windows or Overview, no fading in).
- **Night light** there too: the session daemon reads Settings' night light (kwinrc's [NightColor], as KWin does)
  and sets every screen's gamma through the compositor, easing in and out over half an hour.
- New windows fade in (160 ms), and windows closed from Huginn (the close light, Alt+F4, the dock) fade out and
  shrink a little once they're gone (a picture taken as they're asked to close); not with Reduce Motion.
- The line between two windows snapped side by side can be dragged: both windows follow it (each keeps at least a
  fifth of the screen).
- The dock's window cards show each window live (a small picture every second and a half while they're open,
  `WindowPicture` on the bus).
- Icons: the pictures inside the smoked glass are solid now, as macOS and iOS draw theirs (the app's colour with
  white details, a soft shadow, no glow; `STYLE` in make-icons.py). Huginn OS's and the browser's ravens are in the
  same glass, and Calendar's tile shows today's date.

## Huginn's compositor, rounds 4 and 5: staying up, and day-to-day polish (2026-11-16)

- **The shell comes back by itself** if it stops (a crash): `huginn-session-apps` starts it again, up to five times
  a minute, and the windows stay where they are.
- **Apps reopen when you sign in** (Settings › Desktop & Dock): the session daemon notes the open apps every minute
  and opens them again next time.
- **Windows open where they were**: each app's window comes back at its size and place (`places.rs`,
  `~/.config/huginn/places.json`), and **window rules** for particular apps can be written by hand in
  `~/.config/huginn/window-rules.json` (open on a space, filled, at a size or place).
- **Sharing one window** in calls and recordings: the compositor lists its windows for other programs
  (ext-foreign-toplevel-list) and draws one window alone for them (ext-image-copy-capture), so the portal's
  chooser offers windows as well as screens.
- **Touchpad**: three or four fingers up for the Overview, down to leave it, sideways between spaces; pinch in
  with three or more for the start menu, spread for the Overview.
- **Adaptive sync** (FreeSync, G-Sync compatible) can be turned off in Settings › Desktop & Dock; it's on while a
  game or video fills the screen. Screens are driven at 10 bits per colour where they can be.
- **Sharp older apps** (Settings › Displays): XWayland runs at the largest screen scale and X11 apps are told to
  draw bigger (Xft.dpi, through xrdb) instead of being stretched; apps that ignore Xft.dpi look small, so it can be
  turned off.
- **Screen sharing that doesn't drop**: xdg-desktop-portal-wlr 0.9.0 is built from `third_party/` (MIT) in place of
  Ubuntu's 0.8.1, whose frames could outlive their buffers when a viewer restarted the stream.
- **GameMode by itself** (Settings › Desktop & Dock, "Game mode for games", on by default; `gamemode.rs`): while a
  game fills a screen, the compositor registers it with Feral's GameMode (`RegisterGameByPID` on the session bus),
  as `gamemoderun` would, and lets it go when it stops. A game is a fullscreen window that is Proton's (X11 class
  `steam_app_…`), was started by Steam (`SteamGameId`/`SteamAppId` in its environment), is a Windows program
  (`….exe`), or asked to tear. X11 windows' process ids come from the X server (XRes), so games in Steam from
  Flathub (their own process numbering) count too. `/etc/polkit-1/rules.d/50-huginn-gamemode.rules` lets GameMode's
  helpers run for whoever is at the computer (its own rule wants a `gamemode` group Ubuntu doesn't make, so the
  processor governor never changed). Tested with a stand-in game in the nested session (`gamemoded -s`: active);
  not yet with a real game.
- **Games that start fullscreen** (`shell/x11.rs`): an X11 window that has `_NET_WM_STATE_FULLSCREEN` before it maps
  (Wine/Proton, SDL) is made fullscreen as it maps, and the first-picture placing leaves it be; before, it opened
  as a small window wherever new windows go.
- **Tearing for games** (Settings › Desktop & Dock, "Let games tear"): a game that asks for it (wp-tearing-control,
  as with V-Sync off) gets page flips that don't wait for the refresh while it fills the screen. Smithay is vendored
  in `third_party/smithay` with that one patch (`AtomicDrmSurface::set_tearing`: an async atomic flip first, a
  normal one when the driver refuses).
- **HDR** (Settings › Displays, on screens whose connection offers it): the connection is set to BT.2020 and PQ
  with HDR metadata and 10 bits a colour, and everything drawn (sRGB, as every app draws) is turned into the HDR
  signal by a last pass (`look.rs`: HdrElement), with SDR white at a brightness of your choosing. Apps can't send
  HDR pictures of their own yet (that needs the colour-management protocol); `HUGINN_DEBUG_HDR=1` shows the pass in
  a window.

### HDR from apps, and KWin's gone

- **Apps' own HDR** (`color.rs`, wp-color-management-v1): games and video players can ask what each screen wants
  (BT.2020 and PQ with its SDR white while HDR is on, else sRGB), be told when that changes, and mark a surface as
  HDR. Parametric descriptions with named primaries (sRGB, BT.2020) and transfer functions (sRGB, gamma 2.2, PQ) and
  luminances; ICC profiles and scRGB are refused. On an HDR screen such a surface goes out as it is: the HDR pass
  skips it, except where something is over it (another window, the bar or dock, notifications, the pointer).
  Checked with a small client (`wayland-scanner` + libwayland): the descriptions and their information, the change
  events when HDR or SDR brightness changes, and a PQ window's pixels unchanged while the rest is converted.
  (wayland-backend fills in a new object's data after the request that made it, so the information object, which
  its own `done` ends, is answered from an idle callback: answering at once was a use-after-free.)
  On a screen not in HDR, an app's HDR (or BT.2020) picture is shown in sRGB instead of washed out (`look.rs`:
  the HDR element's other pass): PQ decoded, brightness above a knee rolled off so the picture's brightest (its
  content light level, else the mastering display's, else what its luminances say) just reaches white, colours
  brought into sRGB's. It's drawn under the pointer and under zoom, and goes into screen pictures. Checked: a PQ
  grey of 128 comes out at 181 as worked out by hand, and switching HDR on and off while it's open swaps between
  that and passing it through. Subsurfaces count (players often put the picture in one), and a window filling the
  screen is found where it's drawn.
- **KWin and Plasma's workspace are out of the image** (`config/not-wanted.list`): Huginn's compositor is the only
  session (`/usr/bin/huginn-session`, "Huginn OS" at sign-in) and draws the sign-in screen too (SDDM's
  `CompositorCommand`). Screen sharing goes through xdg-desktop-portal-wlr, everything else through KDE's portal.
  Gone with them: the KWin script, Plasma's lock-screen package, the rounded-corners effect and huginn-grab.
  What Plasma's workspace used to bring that's still used is listed now (plasma-integration, geoclue, hwdata), and
  every listed package is marked as installed on purpose, so `apt autoremove` keeps it.
- "Lock when waking" in Settings › Privacy & Security is honoured by the compositor (it was KDE's locker's).
- **Icons, polished**: every picture is brought to the same visual size and centred (`fit()` in make-icons.py:
  half how much it covers, half how far it reaches, at most a quarter bigger or smaller, never past 164 of 256),
  so a list or a bolt no longer looks small beside a wallet or a controller. The pictures that were only lines
  are solid objects with white details now, like the rest: Activity Monitor's screen, the Passwords key, the
  Screenshot frame, Podcasts and Backup as discs, Contacts as a card. Writer's page is solid (it was see-through,
  murky on the dark glass). Terminal and Reminders keep their own drawings (preferred as they were), only placed
  like the rest.
  Calendar keeps its exact drawing: the dock writes the date at fixed places on it.
- **Signing out** goes through the compositor (`org.huginn.Compositor.SignOut`): every window is asked to close, and
  once they've gone the compositor ends the session itself. Ending it through logind (as before) also ended SDDM's
  helper, which SDDM takes for a crash: no sign-in screen came back. A window still open after 20 seconds (an app
  asked whether to save, and was told Cancel) calls signing out off; signing out again within two minutes goes
  through even so.
- **The sign-in screen** on the compositor: with no session of anyone's it never locks, and the first key goes to the
  greeter (a layer that otherwise only takes keys once clicked). Checked in the VM: the greeter comes up on our
  compositor, takes the password, and signs in to the desktop.

## Fixes from testing on the PC (2026-11-19)

- **Settings that did nothing now work.** Every Huginn process watched the settings file's folder, which only says
  when a file is added or replaced, while the settings were written over in place: a realm, the wallpaper, the dock's
  size and the rest only showed after signing in again. The file is now written whole and put in place
  (`save_atomically`), and the file itself is watched too. Separately, every switch on the Desktop & Dock page called
  a function that made the change instead of making it; they all work now. "Bars under open apps", "Keep snapped
  windows together" and "Spaces on every screen" (off: only the main screen has spaces) were never wired up; they are.
- **The dock makes room** (Settings › Desktop & Dock, on by default): while a window covers its place (filled, full
  screen, or just big, like Settings) the dock slides down out of the way and its surface becomes a strip along the
  bottom edge; pointing there brings it back. It reserves no strip of the screen, so filled windows use the whole
  height; the start menu, an app's island and stacks still open above it.
- **Panels close when you click away.** The Control Centre is now over the whole work area like Today and the menus,
  so a click on a window or the desktop closes it (Escape too).
- **New apps show up at once.** The start menu watches every folder of `.desktop` files (the user's, the system's,
  Flatpak's), and reads them again when one changes; before, a new app appeared only after a restart.
- **Other apps in the dock.** A window is matched to its app by app id, X11 class, the process that made it (a
  Flatpak's own id), and looser likenesses (`org.foo.Bar` ~ bar, `steamwebhelper` ~ steam). A window from a program
  with no `.desktop` file at all (an AppImage, a game a launcher started) still gets a tile, named and pictured from
  the window, with Show and Quit in its island; the bar names it the same way.
- **An app's island stays on the screen.** In the start menu it was placed by the height of the island shown before
  (the rows are laid out a moment later), so a tall one under a tile low in a scrolled list ran off the bottom. It's
  placed again whenever its height changes, above the tile when there's no room below.
- **App menus that fit their apps.** Edit (Undo, Cut, Copy, Paste) is only in apps about typing, or while you're
  typing in a field of another app. Easel, Clips and Tempo have their own groups (File, Edit, Select, Layer, View;
  Clip, Playback, Tools; Transport), as do Books, Passwords, Scan, Contacts, Reminders, Documents, Camera, Machines
  and Recorder, each item only if the app really has it. The menu is taken from the app whose name is in the bar
  (it could be the previous app's while the window list was a moment behind), and `StandardKey` shortcuts are
  recognised, so Undo and friends find Easel's own.
- **Wi‑Fi & Network**: the network in use (Wi‑Fi or the cable) has its own card with its name; its addresses (IP,
  router, DNS, hardware) show as dots until "Show addresses", and hide again when you leave the page. The Ethernet row
  names the connection instead of showing the address.
- **The welcome tour** opens Files for the "Windows and spaces" step when nothing's open (if "open an app" was
  skipped), and points at the window once it's there.
- **Files**: Desktop, Documents, Videos… in the places bar are made if they aren't there yet (clicking one did
  nothing), and the places bar works from the Trash.
- **Software Update tells the truth.** The list is what apt would really put in (`apt-get -s dist-upgrade`), not
  `apt list --upgradable`, which also lists the updates Ubuntu is holding back (phased updates): those were shown as
  ready, "installed", and still there afterwards. After installing, it looks again and says how many went in and what
  is still waiting, with the reason the tool gave. Its arrows now turn the way they point.
- **Code**: suggestions come likeliest first, not in alphabetical order: how well each matches what's typed (the
  same start, any case, the capitals or parts of a name: `gV`, `get_v` → getValue), what you picked lately (kept
  across runs), and what's used near the cursor and often in the file, with the language server's own order as a
  hint. **New File** without a folder asks for a language and starts with a few lines of it; in a folder, "In a
  Language…" does the same. **Languages…** (the start screen, the palette) lists every language with what's there,
  and **Add** puts in its helper and tools: Ubuntu's packages through the system's password prompt (clangd and
  build-essential, Rust, Go and gopls, Node and npm, a JDK, Qt's qmlls, Lua, SQLite, CMake), and the helpers Ubuntu
  doesn't package (TypeScript, Bash, YAML, HTML/CSS/JSON) from npm into `~/.local/share/huginn/code-tools`.
- **Easel paints without lag.** The canvas was put together from every layer (styles and adjustment layers
  included) for each pointer movement, even just hovering with a brush. Now it's made at most once a frame, hovering
  only moves the brush's outline, and during a stroke what's under and over the layer is put together once and each
  frame only the patch the new dabs touched is made again (pixel for pixel the same: checked against the full
  picture). On a 4000×3000 picture a brush step went from about a fifth of a second to under a millisecond.
- **Steam's overlay** (Shift+Tab): nothing in Huginn takes Shift+Tab; the overlay only works in games that draw
  through X11, and SDL 3 picks Wayland on a compositor that offers what Huginn's does. The session now asks SDL games
  for X11 (`SDL_VIDEODRIVER=x11`, overridable per game).
- **Menus and sheets that did nothing.** In Code's file list, New Folder Here, New File Here, Rename, Show in Files
  and Move to Trash closed the menu first, which took the clicked row (and what it was about to do) away with it. The
  same in a dozen other places (Characters, Contacts, Easel, Feeds, Files, Mail, Money, Passwords, Recorder,
  Settings, Tempo, Today): each now reads what it needs, does it, and closes last.

## Huginn AI (2026-11-19)

One AI service for the whole desktop (`apps/huginn_ai.py`), **off until it's turned on** in Settings › AI, which
also says where it runs. Nothing is sent anywhere until it's on and a place is chosen; then only what you ask about,
when you ask.

- **On this computer.** llama.cpp from Ubuntu's archive (`llama.cpp-tools`, with `libggml0-backend-vulkan` and
  Mesa's Vulkan drivers, so it runs on AMD, Intel or NVIDIA cards, or the processor). Four models, downloaded when
  chosen (resumable, with the space checked first) into `~/.local/share/huginn/ai-models`: Gemma 4 E2B (3 GB),
  Gemma 4 E4B (5 GB), gpt-oss 20B (12 GB) and Gemma 4 26B-A4B (15 GB). Settings suggests the one that fits the
  card's memory (16 GB: gpt-oss 20B). One `llama-server` serves every app: started on the first question, on
  127.0.0.1 only and with a token, stopped after 15 minutes unused so a game gets the card's memory back; "Use the
  graphics card" can be turned off.
- **With an account.** Claude (Anthropic), OpenAI, Gemini, GitHub Models (Copilot's models, with a GitHub token),
  Azure OpenAI, OpenRouter (Sign In: their PKCE flow, the key comes back by itself) and anything that speaks
  OpenAI's API (Ollama, LM Studio, your own). Each lists the models the key offers, likeliest first. Keys are kept
  in Passwords (its "ai" drawer) when it's set up and unlocked, else in a 0600 file; if they're in a locked
  Passwords, Huginn AI says so. Chat subscriptions (ChatGPT Plus, Claude Pro, Gemini Advanced, Copilot Pro) can't be
  used by other apps; Settings and Help › Huginn AI say so plainly, and that Gemini's and GitHub's keys have free
  tiers.
- **Search**: Ctrl+Enter (or the "Ask Huginn AI" row) asks what's typed; the answer streams into an island under the
  bar, follow-ups keep the conversation, Escape goes back to the results.
- **Writer**: the sparkle on the formatting island: clearer, shorter, friendlier, more formal, simpler, proofread,
  summarise, carry on writing; on the selection or the whole document; Replace or Insert is one undo.
- **Mail**: summarise a message, draft a reply (or one saying yes, no, or asking for time) that opens ready to edit;
  **Improve** while writing rewrites only what you wrote, not the signature or the quoted message.
- **Code**: the palette's AI: Explain This Code, Fix This Code (told about the problems Code found there), Change
  This Code… and Write Code…; the code is shown first and Replace or Insert puts it in.
- Settings › AI › Where it shows turns it off per app; there's a box to try it; Help has a guide.
- Tested in the nested session against a pretend OpenAI-style and Anthropic-style service (streaming, wrong key,
  models listed and ranked), a pretend llama-server (started once for every app, reused, stopped), and a pretend
  Hugging Face (a download cut short, then resumed). The real downloads and the Vulkan backend on the 9070 XT are
  for the PC.

## System-wide pass and an app round (2026-11-19)

Measured first (every app started with no screen, its time to first picture, memory and messages; the session left
alone, each process's CPU), then fixed what the numbers showed:

- **The theme** is now a `QQmlPropertyMap` made once (`shell/huginn_shell.py`, `Theme`). QML reads `Theme.t.accent`
  straight from it; when dark mode, the realm or an accessibility setting changes, only the values that changed are
  set again. Before, `Theme.t` was a map built afresh in Python on every read: Tempo built it over 5,000 times while
  opening, and any setting at all (the dock's size, say) rebuilt every binding in every open app. Apps start 25–45%
  faster (warm, no screen: Files 0.72 → 0.50 s, Writer 0.87 → 0.57 s, Easel 1.54 → 1.04 s, Tempo 2.75 → 1.03 s).
- **A quiet desktop.** A part file left behind in Downloads kept the live island's progress and the Downloads stack
  animating for ever, so the shell used a quarter of a core and the compositor half of one, doing nothing. Only a
  download that is still growing shows as one now; one that stopped says "didn't finish" and stays still. Idle, in
  the test window: shell 25% → 0.7%, compositor 50% → 10%.
- **The compositor rests** (`compositor/src/udev.rs`): a screen with nothing new for half a second looks again every
  100 ms instead of at every refresh (three screens at 144 Hz were over 400 empty looks a second); any client
  drawing or any input wakes it at once.
- **Lazy imports**: Tempo imports scipy in the background once its window is up (a second at start), Messages imports
  matrix-nio when it first talks to a server (half a second).
- **Bugs found on the way**: Tempo's loop recording with takes ended in a NameError; a slot defined twice; Money gave
  the same warning twice; demo data that used personal names and places (now Astrid's, in
  Reykjavík); folders shown as raw paths ("Pictures › Screenshots" now).

The app round, for every app at once:

- **Every key a menu shows works.** The top bar's menus showed Ctrl+F, Ctrl+N, Ctrl+W, Ctrl+Q, F1… but most apps
  had no shortcut behind them. Each app's menu now handles its own keys (after the app's own shortcuts, and only
  keys with Ctrl or Alt, or the function keys, so nothing typed is taken; Terminal keeps Ctrl+W and friends).
- **Menu entries that pointed at nothing now do something**: Files (new folder and tab, open, trash, find, icons or
  list, hidden files, back, forward, up, the places), Notes (new note, find, heading, checklist, list), Calendar (new
  event, import, month or week), Writer, Sheets and Slides (Open… and export; new, duplicate and delete slide),
  Terminal. New menus: Music and Video (play, next, louder…), Photos (next, edit, rotate, details, trash), Weather,
  Feeds, Messages, Games and Clock.
- **Find… and Ctrl+F in every app with a search box**, and **Escape closes the open sheet** in every app.
- **Open…** (`apps/huginn_picker.py`): any app can ask for Huginn's own Open window through the desktop portal;
  Writer, Sheets, Slides and Calendar's Import use it.
- Writer's formatting island fits a narrow window (the colours go first, then the sizes).
- Checked: the numbers before and after; each new key and menu in the nested session; `scripts/ci-smoke.py` 54/54.
  The compositor's resting is for real screens (the window backend can't show it): try the PC, and if a screen
  ever seems slow to wake, say so.

## Huginn AI, round two (2026-11-19)

Huginn AI in four more apps, each with its own switch in Settings › AI › Where it shows:

- **Notes**: the sparkle on the note's island: tidy up (spelling, headings, lists, nothing dropped), make a checklist
  (inserted below, or in place of the text), summarise, carry on writing. On the selection or the whole note.
- **Documents**: summarise a PDF or a text, or **ask about it**: a question box over the answers, each question
  answered from what the document says (a PDF's text is read with QtPdf, up to 300 pages; a scanned PDF with no
  text says so).
- **Feeds**: Summarise, while reading a story.
- **Translate**: with no offline language packs, Huginn AI does the translating, into any of 22 languages, as you
  type (the fold says it's Huginn AI, and where it runs). With packs, "With Huginn AI" is there for a second opinion
  or a language the packs don't have. Without either, the empty screen says Huginn AI can do it.
- The panel can now hold a question box (`AiPanel.question()`), for asking about something more than once.

## Pro apps, round five (2026-11-19)

### Code
- **Branches**: click the branch in the status bar (or Git › Branches…, or "Git: Switch Branch…" in the palette) to see every branch with when it last changed, switch with a click, start a new one from where you are, or delete one (Git keeps a branch that isn't merged yet and says so). Unsaved files are saved before switching and every open file reloads; a merge or rebase under way, or changes that would be lost, are explained in plain words.
- **Suggest as I type** (Huginn AI, off until you turn it on in the palette or Settings › AI): pause and a suggestion shows in grey after the cursor; Tab takes it, Escape or typing on drops it. A suggestion of several lines says how many. Only the part of the file around the cursor is sent, with a short limit on the answer.
- **Matching brackets**: the bracket by the cursor and its partner are outlined (in red when nothing closes it); Ctrl+Shift+\\ jumps between them.
- **Breadcrumbs** in the status bar: where the cursor is (Shop › add); click one to go to it.
- The signature tip no longer stays up after the call's closing bracket, and messages now show over sheets in every app.

### Easel
- **Distort and perspective** in free transform: Ctrl-drag a corner to put it anywhere, Ctrl-drag an edge to skew, Ctrl+Shift-drag a corner for perspective (the corner across the edge moves the mirror way). Drawn as a true projective map (`QTransform.quadToQuad`), on pixels, selections and smart objects; smart objects keep the distortion (saved in .easel) and it follows moves, crops, resizes and turns of the canvas. Straighten goes back to the box.
- **History** (the clock by Undo, or Edit › History…): every step, to jump back to any one; the undone ones stay, greyed, until something changes.
- **Mirror painting**: the brush and eraser paint across, down or both ways at once, about the first guide or the picture's middle (shown dashed).
- New adjustment layers: **Vibrance** (lifts dull colours most, leaves strong ones) and **Gradient Map** (from the two colours in hand, darker for the shadows; balance, strength, turn round).
- The tool bar fits a narrow window: the sliders lose their numbers and Mirror becomes one button.
- Tested (44 checks): corners, perspective and skew land where dragged, the pixels go there, flips keep the outline, a folded quad still draws; smart objects distorted, saved and opened again; vibrance and gradient map against exact values; history back, forward, to the start and a change dropping what was undone; mirrored strokes across, four ways and about a guide.

### Clips
- **In and Out** (I and O, Alt+X clears): the part is shown on the ruler, and Make the Video can make only it (melt's `in`/`out`), captions included from its start.
- **Slip** (Y, or Alt-drag a clip): the footage slides inside a clip that stays where it is and as long, stopping at either end of the file.
- **Cut Pauses**: takes the pauses out of the picked clip's speech and closes up its track. The bar between quiet and voice comes from the clip itself (a quarter of the way, in decibels, from its quietest tenth to its loudest), pauses shorter than half a second stay, and a little of each pause is kept so words aren't clipped.
- Tested (23 checks, real ffmpeg and melt): the pauses in a made-up talk found to within 80 ms and a short one left alone, the clip cut into three with no gaps and one undo; slips and their limits; the marked part made into a video two seconds long.

### Tempo
- **Make MIDI** from a recording (Region › Pitch, after Find the Notes): the notes sung or played, as tuned, on a new instrument track just under it, timed through the song's tempo map (and a recording that follows the tempo).
- **Tap tempo**: click TEMPO · TAP in the display along with the music; from the third tap the tempo where the playhead is follows (the middle of the last few taps), and a run of taps is one undo step.
- Piano roll: **Legato** (each note held until the next starts, chords together) and **Key** (the song's key shaded on the rows, its root stronger, and new notes put on the nearest row of the key).
- **Controllers in MIDI files**, both ways: the sustain pedal (CC 64), the mod wheel (CC 1) and pitch bend go out with the notes (loops repeated) and come in as the region's drawn controllers.
- Tested (17 checks): pedal, wheel and bend through a MIDI file and back, into a region and out again; legato with a chord; taps at 120 and 100 a minute and a lone late tap ignored; three sung notes (A3, E4, C4) found and made into MIDI at the right beats, under the recording, and tuned into C major when asked.

## Office, pro round one (2026-11-19)

Writer, Sheets and Slides get the treatment the pro apps had: measured against Word, Excel and PowerPoint, the
biggest gaps first. (`huginn_convert.py`, the old converters, is gone: each app has its own now.)

### Writer (`apps/huginn_writer.py`, `apps/huginn_docx.py`, both new; `apps/qml/Writer.qml`)
- **Real pages.** The editor's own text document is laid out in pages: Qt's text layout moves a paragraph that
  doesn't fit to the next page when the document has a page height, so each page is the paper plus a gap, the root
  frame's margins are the page's (the gap added to the bottom one), and the window draws a sheet behind each page.
  Letter, A4, Legal or A5, portrait or landscape, four margin sizes; the paper follows the country (Letter in the
  Americas). Page breaks (Ctrl+Enter). The size fits the window until it's zoomed (Ctrl+wheel, or the zoom island).
- **Headers, footers and page numbers**, with {page}, {pages}, {title} and {date}; a title page can go without them.
  Double-click a page's top or bottom to change them.
- **Formatting**: styles (Title, Heading, Subheading, Heading 3, Body, Quote, Code), any installed font and size,
  bold, italic, underline, strike, raised and lowered, text colour and highlight, alignment, line spacing and space
  after paragraphs, clear formatting; Word's keys (Ctrl+E/L/R/J, Ctrl+Alt+1-3, Ctrl+Shift+N, Ctrl+Shift+L, Ctrl+=,
  Ctrl+Space). Formatting asked for with nothing selected goes on what's typed next; inside a word it takes the word.
  Return after a heading or quote goes back to body text; Return on an empty list item ends the list.
- **Lists** with nine levels (Tab and Shift+Tab, bullets • ◦ ▪, numbers 1. a. i.) and **checklists** (click the box).
- **Tables**: pick the size from a grid; add and remove rows and columns, merge and split cells, a shaded header row;
  Tab goes to the next cell and adds a row at the end.
- **Pictures**, kept inside the document, sized as a share of the text width. **Links** (Ctrl+K; Ctrl+click opens).
  A line across, today's date, and **Contents** made from the headings with their page numbers.
- **Headings** in the left island: every heading with its page, to jump to.
- **Find and replace** (Ctrl+F, Ctrl+H): every match marked, matching capitals or whole words, replace one or all.
- **Spelling** through enchant and hunspell's dictionaries (US and British English, German, French, Spanish, Italian,
  Dutch, Brazilian Portuguese in the image): red waves under words spelled wrong (drawn by the window: Qt Quick's text
  only draws plain underlines), suggestions on the right button, add to the dictionary (~/.config/huginn/words.txt)
  or ignore; the language in Page.
- **Printing** through CUPS (`lp`): printer, copies, pages, both sides; or a PDF instead.
- **PDF** drawn page by page with the headers, footers and numbers.
- **Word files, both ways** (`huginn_docx`): styles, fonts, sizes, colours and shading, raised and lowered text,
  links, pictures, lists with levels (each numbered list starting again from 1), checklists, tables with merged cells
  and shading, page breaks, line spacing and indents, and the page (size, orientation, margins, header, footer, page
  numbers as fields, a title page). Word files read the same things back, nested lists and merged cells included,
  and say what didn't come across (comments, tracked changes, footnotes, equations, shapes, charts, columns, pictures
  placed beside the text, more than one section).
- `fonts-crosextra-carlito`, `fonts-crosextra-caladea` and `fonts-liberation2` are in the image, so Calibri, Cambria,
  Arial, Times New Roman and Courier New text measures the same and Word files keep their line and page breaks.
- Tested (61 checks): every style and format, lists in and out of levels, checklists, tables (rows, columns,
  merging, header row), pictures and their size, page breaks, links, find and replace, the outline, headers and
  footers, spelling (a mistake found with "spelling" suggested, a word learned), saving and opening with the page
  setup, PDF, and Word out and back in with all of it. Our .docx opened in python-docx (styles, the table, the
  picture, the page and footer) and in LibreOffice, whose rendering matches ours. On screen: pages with header,
  footer and number, a picture moving to the next page, spelling waves and suggestions, Find, Headings, the page
  setup, a table from the grid with Tab and a header row, formatting typed on.

### Sheets (`apps/huginn_sheet_engine.py`, `apps/huginn_sheets.py`, `apps/huginn_xlsx.py`, all new; `apps/qml/Sheets.qml`)
- **An Excel-compatible engine** (`huginn_sheet_engine`): a tokenizer and parser for Excel's formula language
  (precedence, percent, ranges, whole rows and columns, other sheets with quoted names, `$` anchors, array arguments),
  error values that travel like Excel's (#DIV/0!, #N/A, #REF!, #NAME?, #VALUE!), dates as Excel's serial numbers, and
  about 120 functions: SUMIFS/COUNTIFS/AVERAGEIFS, XLOOKUP, VLOOKUP/HLOOKUP, INDEX/MATCH, IF/IFS/IFERROR/SWITCH,
  text (TEXTJOIN, TEXT, SUBSTITUTE…), dates (EDATE, EOMONTH, NETWORKDAYS, WEEKDAY…), rounding, statistics and money
  (PMT, FV, PV, NPV, IRR). References shift when copied or filled and follow rows and columns that are inserted or
  deleted, in every sheet; renaming a sheet renames it in formulas.
- **Four panes** (frozen rows and columns above and left, each a TableView of the same cells) with headers that stay
  in step, so a frozen heading row stays put while the rest scrolls. Rows and columns grow as you scroll.
- **Excel's way of working**: typing replaces, F2 edits, Enter/Tab (and Enter back to the row's first column),
  arrows finish a cell typed from scratch; Ctrl+arrows, Ctrl+Home/End, Page Up/Down, Shift to extend, Ctrl+A twice;
  Ctrl+C/X/V as tab-separated text with other apps (formulas shift when pasted); Ctrl+D/R, Ctrl+;, Alt+= (sum),
  Ctrl+B/I/U, Ctrl+Z/Y; a right-click menu. Function names are suggested as a formula is typed, with their arguments;
  cells are pointed at with the mouse or the arrows, and each reference is outlined in its own colour.
- **Fill handle**: drag to carry numbers, dates, months and days on as series and formulas along; double-click to
  fill down beside a column.
- **Formatting**: bold, italic, underline, strike, text and fill colours, alignment, wrapping, size and font, number
  formats (number, whole, currency, percent, dates, ISO date, long date, time, scientific, text) and decimal places;
  column widths by dragging (double-click to fit) and row heights.
- **Sort** by a column (a heading row recognised), **filters** with each column's values to show or hide (the hidden
  rows skipped by the arrows and left out of the sum), **freeze** panes, and a summary (sum, average, count) of the
  chosen cells beside the formula.
- **Charts** over the cells: columns, bars, lines, area and pie, with title and legend, drawn from the cells and
  redrawn when they change; move, resize, change the kind or the cells.
- **Several sheets** in a file: add, rename, duplicate, reorder, delete; formulas reach across them.
- **Excel files, both ways** (`huginn_xlsx`): values, formulas (with the `_xlfn.` names newer functions need, and the
  cached results so other apps show numbers before calculating), shared formulas, fonts, colours, fills, alignment,
  wrapping, number formats, column widths and row heights, frozen panes, filters, merged cells and charts (as
  DrawingML bar, line, area and pie charts). Reading says what didn't come across (functions Sheets doesn't know,
  conditional formatting, data validation, comments, pictures, pivot tables). CSV in and out, and PDF.
- Tested: 79 engine checks (parsing, precedence, errors, every family of functions, dates, reference shifting and
  moving, formats, series) and 47 checks of the app (typing and guessing formats, formulas across sheets, fill,
  copy and paste, insert and delete with references and charts following, sort, filter, freeze, find and replace,
  undo, sheets, charts, and Excel out and back in). Our .xlsx opened in openpyxl (formulas, formats, bold, fill,
  frozen pane, widths, filter, chart) and in LibreOffice. On screen: an Excel file with a frozen heading row,
  filter arrows and a chart; a formula typed with suggestions and pointed cells; the fill handle; the filter list;
  the right-click menu; number formats; a narrow window.

### Slides (`apps/huginn_slides.py`, `apps/huginn_slides_model.py`, `apps/huginn_pptx.py`, all new; `apps/qml/Slides.qml`, `apps/qml/SlideFace.qml`)
- **Free canvas.** A slide is 1920 by 1080 units (1440 for 4:3; one unit is 6350 EMU, so 13.33 by 7.5 inches as in
  PowerPoint) with items anywhere on it: text boxes, 17 shapes (with text in them), pictures, lines and arrows.
  Click to choose, click again (or type) to write; drag to move with smart guides to the slide's middle and edges and
  to other items' edges and middles; eight handles to size (pictures keep their shape), a handle to turn, two ends on
  a line; Shift to keep straight; rubber-band and Shift-click to choose several; arrows to nudge; Ctrl+D, copy and
  paste (between presentations too, and pictures or text from other apps).
- **Layouts with placeholders** (title, title and text, section, two columns, title only, blank) that keep their text
  when the layout changes; empty placeholders say what goes in them. Titles and text shrink to fit, as PowerPoint's
  placeholders do; text boxes grow with their text.
- **Text** in Qt's rich text: fonts, sizes, bold, italic, underline, strike, colours, alignment, line spacing, bullets
  and numbering with nine levels (Tab, Shift+Tab), sizes that step down by level. A run keeps only what differs from
  its place's defaults, so a new theme re-colours and re-fonts everything not set by hand.
- **Six themes** (Realm, Paper, Night, Dawn, Ocean, Chalk: colours, heading and body fonts, a decoration) and slide
  backgrounds (theme, colour, gradient, picture; one slide or all). Shapes filled with a theme colour follow the theme.
- **Arrange**: forward, back, to the front or the back; align left, centre, right, top, middle, bottom (to the slide or
  to each other) and spread evenly.
- **Transitions** (fade, push, wipe, zoom, cover, with their time) and **builds** (appear, fade, rise, zoom; whole items
  or one paragraph at a time, in an order shown beside each item). Hidden slides.
- **Presenting**: full screen with transitions and builds; click, Space and arrows, B and W to blank, a number and Enter
  to jump, Esc to stop. With two screens the show goes to the other one and this one has the **presenter view** (the
  slide as shown, what comes next, notes in a size you choose, a timer and the clock, every slide to jump to);
  Alt+F5 opens it on one screen to rehearse.
- **PowerPoint files, both ways** (`huginn_pptx`). Out: a master, a layout for each layout used, the theme's colours and
  fonts, every item where it is (text runs, bullets, levels, alignment, autofit; preset shapes; pictures), slide
  backgrounds, notes, transitions, builds as entrance effects (by paragraph too) and hidden slides. In: placeholders
  take their place and text styles through the layout and the master; theme colours (with their tints and shades) and
  fonts; shape styles; groups flattened; pictures cropped; tables as cells; the master's and layout's own shapes (logos,
  bands) kept as the deck's design frame; backgrounds, notes, transitions and entrance builds; the file's design kept
  until another theme is picked. Footers, charts, SmartArt and other effects are listed as not carried over.
- **PDF** drawn by Qt's painter from the same model the window uses: vector shapes and real text.
- Tested: 75 checks of the model and the backend (placeholders, typing and formatting through the editor, lists and
  levels, numbering toggles, alignment, shapes and theme fills, pictures, text boxes growing, moves as one undo step,
  aligning and ordering, lines both ways, duplicate, copy and paste, builds, transitions, notes, backgrounds, layout
  changes keeping text, shrink to fit, hidden slides, themes, find and replace, saving and opening, the first format
  upgraded, PDF, and PowerPoint out and back in with all of it), checked in python-pptx and rendered by LibreOffice;
  17 checks reading a deck made with python-pptx's PowerPoint template (layouts, inherited places and bullets, theme
  fills, white text from a shape's style, pictures, a text box, notes, a table). On screen: typing into placeholders,
  bullets and levels, the shapes menu, dragging with guides, builds by paragraph while presenting, the presenter view,
  a PowerPoint file opened and re-themed.

## Ready for real hardware (2026-11-19)

Before the first start on a desktop PC (a Radeon RX 9070 XT and three screens):

- **Waking from sleep.** The lock screen used to start when the computer was already going to sleep, so it was
  still starting when the computer woke (a black screen for a second or two). The compositor now holds a logind
  "delay" inhibitor: going to sleep, it locks, waits until the lock screen has been on screen for a couple of frames
  (3 s at most), then lets the computer sleep; waking shows the lock screen at once. Waking also counts as someone
  being there: a screen switched off before the computer slept comes back on (the key that wakes it never reaches the
  compositor), and the idle time starts again.
- **Screens.** A screen plugged in for the first time runs at its own resolution and the fastest refresh rate it
  offers at that resolution (many 144 Hz screens name a 60 Hz mode as the one they prefer), and gets a size of things
  from how sharp it is: pixels to the inch, a desktop screen seen from further away than a laptop's, in quarter steps
  (a 27" 4K screen 150 %, a 27" 1440p one 100 %); screens that report only their shape are left at 100 %. Anything
  set in Settings › Displays still wins. The graphics stack in the image already covers the RX 9070 XT (RDNA 4):
  Linux 7.0, Mesa 26.0.8 with RADV, and linux-firmware 2026-03 with its gc_12_0_1, psp_14_0_3, smu_14_0_3 and
  dcn_4_0_1 firmware.
- **A problem report** (`apps/huginn_report.py`, Settings › About › Make a Problem Report, or `huginn-report` from a
  terminal or a text console): the system's log since the computer started, its warnings and errors and the errors of
  the start before, the kernel's messages, the desktop session's own log, crashes of the last week with their stacks,
  the hardware (PCI and USB devices, the graphics drivers through glxinfo and vulkaninfo, the screen connectors and
  the screens as the compositor has them, sound, network devices, Bluetooth, temperatures), services that failed and
  Huginn OS's version, as plain text files in one .zip in Documents. Your name, user name and computer's name,
  network and Bluetooth device names, IP and MAC addresses and e-mail addresses are replaced before anything is
  written; nothing from your own files goes in. `usbutils`, `mesa-utils`, `vulkan-tools`, `rfkill` and `lm-sensors`
  are in the image for it (`57-huginn-report.list`).

## Daily use, round one (2026-11-19)

- **Clipboard history** (`apps/huginn_clipboard.py`, `shell/qml/ClipPanel.qml`, both new): Super+V shows what was
  copied lately, text and pictures (50, plus any pinned), newest first; type to find, Up/Down and Enter or a click to
  pick, Delete to remove, a pin to keep one. Picking puts it back on the clipboard (`wl-copy`), waits until the
  clipboard really holds it, then asks the compositor (`org.huginn.Compositor.Paste`) to press Ctrl+V into the window
  in front once the panel has let go of the keyboard. A watcher started with the session (`wl-paste --watch`) keeps
  the history in `~/.local/share/huginn/clipboard` (0700), only while it's on: off until turned on (the first Super+V
  asks, or Settings › Privacy, which also clears it). Copies marked as secret (`x-kde-passwordManagerHint`, as
  Passwords and Authenticator now mark theirs) and copied files are never kept.
- **The keyboard comes back.** When one of the shell's panels that takes the keyboard (Search, the start menu, the
  app's menu, Today, clipboard history) closes, the window in front gets the keyboard back at once; before, typing
  after closing Search went nowhere until a click.
- **A top bar on every screen** (Settings › Desktop & Dock › Top bar › On every screen, on by default): each other
  screen gets its own bar, with the clock, the app in front and the status icons. The dock and the widgets stay on
  the main screen. Today, the app's menu, the control centre, Search and clipboard history open on the screen the
  pointer is on (the compositor now puts a layer surface that asks for no screen there, not on the first one).
- **Files: pictures of documents.** Besides pictures, videos and PDFs, Files now shows the first page of Writer's
  documents (.html with Writer's mark, .docx), the first slide of presentations (.hslides, .pptx), the top-left of
  spreadsheets (.hsheet, .xlsx, worked out), and the picture LibreOffice keeps in every OpenDocument file. Writer's
  .docx and Slides' .pptx now carry a small picture of their first page as Word and PowerPoint do
  (`docProps/thumbnail.jpeg`), so other file managers show it too.
- **Printers by address** (Print & Scan): "Add a printer by its address" takes an address, a name on the network or an
  ipp:// address and adds it as a driverless printer (`lpadmin -m everywhere`, which asks the printer what it can
  do); for printers on another network or that don't announce themselves. Remove takes one off (asking first). Jobs
  waiting to print were already listed with Cancel. The first user is in the `lpadmin` group, so no password.
- Tab now moves between text boxes everywhere (`TextBox.qml`).

## Office, round two (2026-11-19)

- **Writer: comments and tracked changes** (`apps/huginn_review.py`, new). Select words and Ctrl+Alt+M (or right-click
  › Comment): comments, with replies, Resolve and Delete, in a Review tab on the left. Track changes (Ctrl+Shift+R, or
  the Review tab): what is typed is underlined in blue and what is deleted stays, struck through in red, signed with
  the account's name, until accepted or rejected one at a time (the tab, the right-click menu, Review › Next change)
  or all at once; deleting your own unaccepted insertion just removes it. The marks live in the characters' format
  (the tool tip, Qt's HTML title attribute) with who and when in a `huginn-review` meta tag; because Qt 6.10 reads
  title attributes but doesn't write them, the saved file also lists where each mark is, with a checksum of the text,
  and puts them back on opening. Word's `w:ins`, `w:del`, `w:moveFrom`/`w:moveTo`, comments (`comments.xml`, replies
  as further paragraphs) and `trackRevisions` come in from .docx and go out to it; Writer no longer reports them as
  dropped.
- **Sheets: Highlight cells** (conditional formatting, `apps/huginn_sheet_rules.py`, new): greater/less than, between,
  equal to, text that contains, duplicates and unique values, top and bottom N, above and below average, empty,
  errors, colour scales (two or three colours) and data bars, the first matching rule colouring a cell (scales and
  bars add to it); rules follow inserted and deleted rows and columns, can be reordered, and go to Excel's
  `conditionalFormatting` with `dxfs` and come back (icon sets and formula rules are reported as not come across).
- **Sheets: Pivot tables** (Data › Pivot table): rows by one column, optional columns by another, and the sum, count,
  average, smallest or largest of a third, on a new sheet built from SUMIFS-family formulas, so its numbers follow
  the table; Refresh (an island on the sheet, or Data › Refresh the pivot table) brings in new names and rows added
  under the table. Gaps are left empty, as in a pivot table.

- **Slides: tables and charts.** A table (rows of text, a heading row, stripes, a theme colour and three text sizes)
  and a chart (columns, bars, lines or a pie, with a title and a key) are items like the others: moved, sized, turned
  and built in. They are drawn by `huginn_slides_model.paint_table`/`paint_chart` (the window shows them as pictures
  from the cache, redrawn when they change; PDF export, thumbnails and the show draw them the same way), and edited
  in a grid (double-click, or Edit the Cells / Edit the Data), a chart's series along the top and labels down the side.
  PowerPoint gets real `a:tbl` tables and real charts (`ppt/charts/chartN.xml`, with the numbers written in rather
  than a workbook behind them); from PowerPoint, tables without merged cells and column, bar, line, area and pie
  charts come in as Slides' own (tables with merged cells still come in as separate cells, to keep their look).
- The menus' Cut, Copy, Paste, Select All, Undo and Redo in Slides now go to a box being typed in (a table cell, the
  notes, Find) before the slide's items.

## Daily use, round two (2026-11-19)

- **Keyboard shortcuts of one's own** (`compositor/src/shortcuts.rs`, new; Settings › Keyboard Shortcuts, `SetKeys.qml`):
  the compositor's shortcuts now come from a table, `~/.config/huginn/shortcuts.json` over the defaults, read again when
  Settings asks (`org.huginn.Compositor.ReloadShortcuts`). Every one of Huginn's can be given other keys or turned off;
  a key taken from another shortcut is said. "Your own" open an app (`app:<desktop id>`) or run a command, through the
  shell (`run:` keys), so the dock shows them starting. While Settings listens for new keys it pauses the shortcuts
  (`PauseShortcuts`, 30 s at most), so Super+E reaches it. Keys are matched without Shift and in the Latin layout,
  so Super+. is the same key in any layout. Fixed: Super and Alt on their own, Super+1…9, Alt+Tab, the consoles and the
  hardware keys.
- **New keys**: Super+E Files, Super+I Settings, Ctrl+Alt+T Terminal, Super+D shows the desktop (every window on the
  space out of the way; again, and they're back), Super+Alt+←/→ moves the window in front to the screen beside it
  (by where the screens are, going round), at the same place on it and snapped or full as it was.
- **Emoji and symbols on Super+.** (`shell/qml/EmojiPanel.qml`, `huginn_chars.EmojiPicker`): Characters' emoji (from
  Unicode's emoji-test.txt) and symbols, read the first time it opens; type to find, arrows and Enter, recent ones
  first, skin tones. The one picked is typed into the window in front through the clipboard and Ctrl+V
  (`huginn_clipboard.type_text`), and what was on the clipboard is put back after; clipboard history leaves both alone.
- Checked: today's ISO in QEMU (no KVM): GRUB, the boot splash, the live session with the installer, then the
  desktop, widgets and the Welcome tour. Without a graphics card the shell takes a few minutes to come up the first
  time.

## Several screens, round two (2026-11-19)

- **The top bar and dock go to the main screen.** Settings › Displays › Make Main only reached the widgets: Qt puts a
  window on the screen the compositor names first, so the bar and dock stayed there. They're placed on the main screen
  now (`Shell.qml`: `mainScreen`), and move when it changes; a layer surface can't change screens, so it's made again
  on the other one (`moveTo`).
- **Windows stay on their screens** (`wm.rs`: `screens_changing`, `screens_changed`). Before the screens change (one
  plugged in or out, switched on or off in Settings, a monitor that drops off its connection while asleep, or screens
  moved on the map) the compositor notes which screen each window is on (by its make, model and serial number) and
  where on it; after, a window stays there, at the same place, snapped or full as it was. A window whose screen went
  away goes to the main screen and remembers its own; when that screen comes back it goes home, unless it was moved
  since. Windows on other spaces and minimised ones too. Which screen a window is on is now the one its middle is on
  (the space's own list lags a move just made), so maximising and snapping right after a move use the new screen.
- **The pointer can't get lost.** It was clamped as if the screens stood in a row from the top left; with screens of
  different sizes, or set above or below each other, it could go where no screen is. It now slides along the edge of
  the nearest screen; a tablet's (or a virtual machine's) pointer spans the box round them all.
- **The Overview on every screen**: each screen's windows spread out on it, with their names; the spaces and the search
  are on the screen the pointer is on (`OverviewOverlay.qml`: `main`, `screenName`).
- **The dock comes to you** (Settings › Desktop & Dock › Moves to the screen you're using, on): rest the pointer at the
  bottom edge of another screen for a moment and the dock moves there. The compositor tells the shell when the pointer
  reaches a screen's bottom edge (`edge:<screen>`, only with more than one screen).
- **Identify** (Settings › Displays): each screen's name over it for a few seconds, with its size and "Main screen".
  Screens are named by their model ("DELL U2723QE") where it's known, with the socket when two are the same model.
- Checked with a second screen added to the compositor's window for trying it (`HUGINN_DEV=1
  HUGINN_DEV_SECOND_SCREEN=1280x800`, the window backend only): Super+Alt+→ and snapping on the second screen,
  turning it off and on (snapped and maximised windows went and came back), Make Main moving the widgets and the bar,
  the dock moving there and back, Identify, and the Overview showing only the first screen's windows on it.

## Office, round three (2026-11-19)

- **Writer: footnotes** (Ctrl+Alt+F, Insert › Footnote, right-click › Footnote…). A footnote's mark is a raised number
  that links to the note (`#fn-<id>`), the notes' words kept with the document (`huginn-footnotes`). They number
  themselves in order; each page keeps room at its bottom for its footnotes (the most any page needs, so pagination
  stays Qt's own), drawn above the footer on screen, in print and in PDF. Text typed straight after a mark (Qt carries
  a link on to it) is given its own look back. Word's footnotes come in and go out as Word's own (`footnotes.xml`,
  with the separator lines and Word's footnote styles); endnotes come in as footnotes.
- **Sheets: choices** (Excel's data validation, `apps/huginn_sheet_checks.py`, new): a list to pick from (typed out, or
  the cells of a range, on this sheet or another), whole numbers, numbers, dates or a length of text, between, at
  least, at most, exactly, not. The cell in front shows the list's arrow (or Alt+↓); anything else is turned away and
  the cell stays open, or let in with a warning. Checks follow rows and columns inserted and deleted, and go to and
  come from Excel's `dataValidations` (list formulas from a range or quoted, dates as serial numbers, stop or
  warning); ones by formula or a named range are reported.
- **Sheets: notes on cells**: a red corner, the note shown when the pointer rests on the cell, written from the
  right-click menu; they move with rows, columns and sorting, and go to and come from Excel's comments (with the VML
  drawing Excel needs to show them).
- **Slides: groups** (Ctrl+G, Ctrl+Shift+G, Arrange, right-click): a click chooses the group, a second click the item
  in it; the group's box has handles that size everything in it together, as one undo step. A group stays together in
  front-to-back order; copies are groups of their own. PowerPoint's groups come in as groups (a group in a group joins
  it) and go out as `p:grpSp`.
- **Slides: numbers, date and footer** (Slide › Numbers, date and footer…): the slide's number, today's date or one
  typed, and a line of text, where PowerPoint puts them, on title slides or not; shown while editing and presenting
  and in PDF, and written to PowerPoint as its own `sldNum`, `dt` and `ftr` placeholders (a field for the number and
  for today's date), read back from them.
- **Slides: see-through colours** from PowerPoint (`a:alpha`) are kept (as #AARRGGBB) and written back; the Realm
  theme's orb came back solid after a trip through PowerPoint.
- Tested: 35 checks of choices and notes (lists typed and from cells, spelling as listed, turning away and warning,
  whole numbers, dates, splitting a check, rows inserted, notes moving and sorting, undo, .hsheet and Excel out and
  back, openpyxl reading both), 21 of Slides (footers on and off title slides, dates, groups kept together through
  ordering, copies, a group of one coming apart, sizing as one step, PowerPoint out and back), 23 of footnotes
  (numbering and renumbering, typing after a mark, deleting, saving and opening, Word out and back, endnotes, PDF);
  the earlier suites still pass (Sheets 47 and 79, Slides 69 and 12, Writer 61, review 40). On screen: a list picked
  from and a value turned away, a note shown on hover, the Choices panel, a group chosen and sized, the footer on a
  slide, a footnote written and shown at the bottom of its page.

## Three screens, first start (2026-11-19)

- **Arrange them, once**: two or more screens that have never been arranged (no place saved for any in
  `~/.config/huginn/displays.json`) stand side by side in the order their sockets come, which may not be how they
  stand on the desk. Fifteen seconds after signing in, a notification ("Huginn OS found three screens") offers
  Arrange Them, which opens Settings › Displays (drag the screens, Identify, Make Main). It's asked once
  (`~/.local/state/huginn/asked-to-arrange`), and tried again a little later if the notification server isn't up
  yet. Checked in the nested session with a second screen: the banner and its button.

## Office, round four (2026-11-19)

- **Sheets: merged cells** (Format › Merge and centre, Unmerge; right-click): Excel's merged cells were kept but shown
  as separate cells; now the first cell draws over all of them (its value, fill and alignment), the cells it covers
  draw nothing, and a selection never cuts one (clicking a covered cell chooses the whole of it; arrows step over it).
  Merging keeps the first cell's value, as Excel does, and says how many others went. Merged cells move with rows
  and columns put in and taken out (and go when all their rows or columns do), undo with the sheet, and go to and
  come from Excel as `mergeCells` (openpyxl reads them back).
- **Writer: pictures beside the text** (the picture's island › Text beside: No, On its right, On its left): the
  picture floats to that side and the text wraps round it (Qt's `float`). Word's pictures with Square, Tight or
  Through wrapping come in that way (the side from their alignment, else from where they sit across the text), and
  go out as Word's anchored pictures with Square wrapping (`wp:anchor`, `wp:wrapSquare`, aligned left or right).
  Pictures placed freely elsewhere (in front of the text, behind it) still come in line, and the notice says so.
- **Writer: text boxes' words**: they were dropped. A text box (Word 2010's `wps:txbx`, or VML's `v:textbox`; only
  the first of `mc:AlternateContent`'s choices, so not twice) comes in as boxed text, a one-cell table with a thin
  border, after the paragraph it was anchored to, at its width and to the right when Word had it there.
- **Slides: SmartArt** comes in as the shapes PowerPoint last drew it with (the diagram's drawing part, which
  PowerPoint keeps beside its data for apps that can't lay diagrams out, found through the data part's
  `dataModelExt`): its boxes, arrows and words, where they were, as a group. Only a diagram without that drawing is
  still left out.
- Tested: 21 checks of merged cells (an openpyxl workbook in, shown, merging and unmerging, rows and columns in and
  out, undo, out to Excel and read back by openpyxl), 11 of Word's side pictures and text boxes (python-docx files in,
  Qt keeping the float, out to Word and read back by python-docx, and in again), 9 of setting a picture's side in
  Writer (left, right, back in line, saved and opened), 7 of SmartArt (a python-pptx deck with a diagram); the
  earlier suites still pass (Writer 57, review 40, footnotes 24, Sheets 47, 37 and 79, Slides 75, 22 and 12). On
  screen: a sheet with a title merged across five columns, a label down two rows and a note block.

## Huginn's compositor, round six (2026-11-19)

- **Keep on top** (Super+Ctrl+T, the app's menu › Window › Keep on Top, which reads "Stop Keeping on Top" while it is):
  a window kept on top has a z-index one above the others (`shell/element.rs`), so whatever comes forward stays under
  it; the window list says so (`above`). **Picture-in-picture** windows (Firefox's "Picture-in-Picture", Chromium's
  "Picture in picture") are kept on top and on every space by themselves.
- **Show the same on two screens** (Settings › Displays › Show: its own desktop, or the same as another): the screen
  goes over the other on the desktop at a size of things that fits all of it, and draws that screen's bar, dock and
  wallpaper (`displays.rs`: `MirrorOf`, `update_mirrors`; `render.rs`). Windows, the Overview, snapping, new panels
  and the dock's edge never take it for a screen of its own. Kept in displays.json, so it comes back when plugged in
  again; stopping puts it back at its own size, to the right of the others.
- **Where apps open** (Settings › Desktop & Dock): an app's windows on a chosen screen (by make, model and serial, so
  the same monitor whatever socket it's in, or "the main one"), on a space, filling the screen, kept on top. Written
  to the window rules (`window-rules.json`), which now take `screen` and `ontop`.
- **Dialogs**: a window with a parent (a dialog) opens over the middle of it, not where the app's main window last was
  (which also sized dialogs like the main window); its dialogs stay over it when it comes forward, and a modal one
  (xdg-dialog-v1, which Qt and GTK use) takes the keyboard when its window is clicked.
- **Apps told you've stepped away** (ext-idle-notify-v1: chat apps' "away"), held off while something keeps the
  screen awake.
- **Pointer shapes**: apps can ask for them by name (cursor-shape-v1), and the compositor draws the shape asked for
  (resize arrows, the text I-beam, the hand…) from the cursor theme instead of always the arrow, with its hotspot;
  at the screen's size of things (a 150 % screen gets the 48-pixel pointer, not a blurry 24).
- **Frame times** (Super+Alt+F, Settings › Displays › Frame times): each screen's frames a second, the time between
  frames and the longest, how long drawing took, and frames that came late (over one and a half refreshes), over the
  last second, in its top-right corner (`frames.rs`, `org.huginn.Compositor.FrameStats`). "Resting" when nothing
  changes, because then nothing is drawn.
- **Lighter glass** (Settings › Displays › Glass: Full, Light, Off): Light blurs from a quarter of the pixels with
  three levels instead of four.
- Dragging between X11 apps and Wayland apps was already wired in (Smithay's XWayland drag and drop); not tried here.
- Checked in the compositor's window with a second screen: keep on top (the window stayed over one brought forward),
  the menu's label, frame times on screen, Show the same (on and off, with the window list unchanged), a rule opening
  Files on the second screen kept on top, Settings' rule editor writing it, a Qt dialog opening over its window and a
  click on that window leaving the modal dialog in front with the keyboard.

## Settings, gone over (2026-11-19)

Every page checked against what really acts on it in Huginn's own session. What didn't take effect:

- **Language & Region**: nothing read plasma-localerc, and only en_US existed. `huginn-session` now exports `LANG`,
  `LANGUAGE` and the `LC_*` formats from it when the system has the locale, and choosing one it hasn't makes it first
  (`/usr/libexec/huginn-system-settings locale ll_CC`, through pkexec: `org.huginn.system-settings`).
- **Notification sounds**: nothing played one. The session daemon now plays the app's own (`sound-file`,
  `sound-name`) or Huginn's for each new notification, unless sounds are off for every app or that one, Do Not
  Disturb holds it, or the app asked for none (`suppress-sound`). **Show what a notification says** is used: Never
  keeps banners to the app's name ("Open the Control Centre to read it"); When unlocked does that while locked.
- **Screen lock › Lock after**: only turning the screen off locked it. The daemon now locks after the minutes chosen
  (kscreenlockerrc's Autolock and Timeout), once each time it's left, held off like the screen by anything keeping
  it awake; a screen that turns off sooner stays unlocked until then. Lock before sleep follows LockOnResume.
- **Empty the Trash by itself**: nothing emptied it. The daemon deletes what's been in the Trash longer than the days
  chosen (ktrashrc), a minute after signing in and every six hours, by each item's DeletionDate.
- **Remember recent files** (off): Huginn's apps still noted files. It's now kdeglobals' `[RecentDocuments]
  UseRecent` (which `huginn_recent.note` and KDE's apps read) and GNOME's `remember-recent-files` for GTK apps.
- **Pointer size**: the compositor drew 24 pixels whatever was chosen. It reads kcminputrc's `cursorSize` and
  `cursorTheme` (again on `ReloadAccess`, for X11 apps' pointer too), and the session exports them.
- **Zoom › When the pointer moves**: only "follow it" worked. Keep it centred and Push at edges now work
  (`look::zoom_origin`), and the pointer is drawn over what it points at as the zoom shows it.
- **Flash the screen for alert sounds**: nothing rang. The compositor now has the system bell (xdg-system-bell-v1):
  it flashes every screen white for 0.3 s (`render.rs`: `flash`) when Accessibility says so, else the shell plays
  the alert sound.
- **Keyboard layouts**: no way to switch, and the page named Search's shortcut. Super+Ctrl+Space (or a click on the
  letters the top bar now shows with more than one) goes to the next (`org.huginn.Compositor.KeyboardLayout`,
  `SetKeyboardLayout`). **Super+Alt+S** (screen reader), which Accessibility named, now exists.
- "Meta" became "Super" where Settings still said it.

Added:

- **Appearance › Wallpaper › A picture**: one of your own (the newest in Pictures, or any through the Open window),
  copied to ~/.local/share/huginn/wallpapers; the shell's `wallpaper` setting, drawn over the realm's scene, which
  then isn't drawn.
- **Sound › Alerts**: the alert sound (Bell, Chime, Soft, Knock, Question, Warning, None), its volume, and a click
  when the volume keys change it (`huginn_sounds.py`, ~/.config/huginn/sound.json).
- **Keyboard & Mouse**: Num Lock when you sign in (kcminputrc's NumLock), and for each mouse and touchpad: mouse
  acceleration (off is libinput's flat profile, for games), scroll speed (the compositor scales what the device
  sends), and a touchpad's right-click (two fingers or the corner).
- **Displays › Brightness** for monitors over the cable (DDC/CI, with ddcutil, now in the image, i2c-dev loaded and a
  uaccess rule), each by its own slider; only the last value waiting goes, as monitors answer slowly. **Night light**
  "Sunset to sunrise" uses the real times, from the time zone's city (`huginn_sun.py`, zone1970.tab): nothing asks
  where the computer is.
- **Users › Sign in by itself** (the sign-in service's [Autologin], the file the installer writes; through the same helper).
- **About › Name › Rename…** (hostnamed: the pretty name, and the host name made from it).
- **Wi‑Fi & Network › DNS › Change…**: servers of your own for the network in use (NetworkManager, reapplied at once).
- **Printers & Scanners**, a page of its own: the printers CUPS knows, which is used first, removing one, adding one
  by its address, the print queue, and the scanners (as Print & Scan reads them).
- Search finds all of these.

Checked in the compositor's window: the wallpaper picture, switching layouts by keys and by the top bar, the alert
sound saved, Num Lock written, night light's sunset times, the bell flashing (measured), the three zoom modes, the
screen reader's shortcut, every page drawn in the preview with no new QML warnings. Tests: settings_r_test (40),
notify_r_test (10), lock_r_test (8). Not checked here: monitors' brightness, mouse acceleration and scroll speed, Num
Lock's light, automatic sign-in and renaming (they need the real hardware and system services).

## Make it yours: live wallpapers, icons and pointers (2026-11-19)

- **Live wallpapers you make** (Settings › Appearance › Wallpaper › Made by you › Make one; `SetLiveMaker.qml`): a
  realm's scene (its shader) in colours of your own, a picture of yours (drift, breathe or still) or a video of yours
  (looping, without sound), with snow, rain, stars, fireflies, lights, leaves or embers over it (Qt Quick Particles,
  sprites in `live/sprites`), how many, their colour, the speed, and darkening a picture or video under them. A live
  preview plays as you go; five ideas start you off. Kept in ~/.local/share/huginn/wallpapers/live/<id>/ (wallpaper.json,
  its picture or video copied in, still.jpg for the choices); `CustomWallpaper.qml` (next to the realms' scenes) draws
  it on the desktop and in the preview. Share… makes a .huginn-wallpaper (a zip of the folder) in Documents; Add from a
  file takes only its wallpaper.json, its one picture or video and its still (`huginn_looks.py`).
- **Every live wallpaper rests while a window fills its screen** (≥ 88 % of it, on the space in view: a game, a film,
  a filled window), the realms' scenes too (`Shell.qml`: `filled`). Measured here: the shell's work fell to what it is
  with the wallpaper still.
- **Icons** (Appearance › Icons): each icon theme shown with its own folder and six app icons (Huginn's own with its
  glass tiles); choosing one sets Qt's theme in Huginn's shell and apps at once (`iconTheme` in the shared settings,
  `follow_icons`), kdeglobals for KDE's and Qt's apps and GNOME's setting for GTK's. Other apps' icons are on Huginn's
  glass only with Huginn's own; with another theme they show that theme's. **Change an app's icon…**: a picture of
  yours made a 256-pixel icon (on Huginn's glass with `huginn_iconwrap`, or as it is) and the app's .desktop file in
  ~/.local/share/applications pointing at it (a marked copy; **Its Own Again** takes it away, or puts the icon back in a
  file of your own).
- **Pointer** (Appearance › Pointer): each pointer theme shown by its own arrow, hand, text, wait and move pointers
  (read from its Xcursor files), with the size; choosing one sets the compositor's pointer at once (`ReloadAccess`),
  kcminputrc, GNOME's setting and X11's default (~/.icons/default).
- **While an app opens**: the shell tells the compositor (`Launching` on org.huginn.Compositor), and the pointer is the
  realm's turning drop beside the arrow until the app's first window appears, or for 8 seconds at most. A pointer an app
  asks for itself (text, hand…) is left alone.
- **Themes from a file** (both cards: Add from a file, Find More → gnome-look.org): a downloaded .tar.gz, .tar.xz, .tar.bz2
  or .zip, unpacked with tarfile's "data" filter (nothing outside, no odd links), every icon or pointer theme in it put in
  ~/.local/share/icons; ones added can be removed (the system's can't).
- In the image: elementary's icons and pointers, DMZ (white, black) and Oxygen's pointers (five colours).
- Checked in the compositor's window: making, saving and using a live wallpaper (scene, picture, video), the ideas,
  effects coming and going, a window filling the screen resting it, switching icon themes (the start menu's other apps
  changed, Huginn's kept their tiles), a pointer theme written everywhere, Files given a picture of its own in the dock.
  looks_test (42).

## Helpers out of the start menu (2026-11-19)

Every app in the start menu is now Huginn's own. The programs that work behind them (KDE Connect behind Phone, FreeRDP
behind Screen Sharing and Machines, Calf and setBfree behind Tempo, Kvantum's manager behind Huginn's theming of Qt
apps) showed up in the start menu and Search too; `config/hooks/42-helpers-out-of-the-menu.sh` gives each a copy in
/usr/local/share/applications with NoDisplay=true, so they still run and open files as before.

## Gaming, round two (2026-11-20)

- **The screen stays on while you play**: the compositor counts a fullscreen game (the same test as GameMode's,
  `gamemode.rs`) as a reason not to dim, turn off, lock or sleep, so playing with only a controller (no keyboard or
  mouse input) no longer blanks the screen. `huginn_sessiond.py` now also answers `org.freedesktop.ScreenSaver` on
  the session bus (`Inhibit`/`UnInhibit`, `GetActive`, `GetSessionIdleTime`, `SimulateUserActivity`, `Lock`), which
  Steam, SDL games, browsers and video players use to keep the screen on; an inhibitor goes when its program leaves
  the bus. Checked in the nested session: idle time stays 0 while the stand-in game is fullscreen, and an Inhibit
  call is listed until UnInhibit.
- **Game stats in the corner** (Super+Alt+G, or Settings › Desktop & Dock › Game stats; `frames.rs`,
  `shell/huginn_hwstats.py`, new): the frames a game hands over each second, counted by the compositor at each commit
  of its window (so a game that tears can show more than the screen's Hz), with the average and longest frame time;
  graphics card load, temperature, memory, clock and power; processor load and temperature; memory in use. Read from
  the kernel's files once a second while it shows (NVIDIA's driver: `nvidia-smi`, from a thread). Checked in the
  nested session over a window.
- **A bigger shader cache**: `huginn-session` sets `MESA_SHADER_CACHE_MAX_SIZE=10G` (Mesa's default is 1 GB, which a
  few big games outgrow and then compile shaders again, stuttering, on every start).
- **Xwayland told its main screen afresh** when it restarts, so X11 games open on the main screen again after it has.
- **Game bar on Super+G** (`shell/qml/GameBar.qml`, new): over the game, on the screen it's on: frames per second,
  graphics card load, its memory, processor load; switches for Do Not Disturb, the microphone (`wpctl` on the
  default source), the stats in the corner, and a screenshot (taken once the bar has gone); a volume slider; whether
  GameMode is on. Super+G again, or Escape, closes it. The shortcut can be changed in Settings › Keyboard. For this
  the compositor now draws Overlay-layer surfaces above a fullscreen window and gives them the pointer and keyboard
  first (`render.rs`, `input_handler.rs`); before, a fullscreen window covered everything.
- **Settings › Graphics** (`apps/qml/SetGraphics.qml`, new): the card's name and driver, Mesa's version, and live
  readings (busy, temperature, power against its cap, memory, fan, clocks) from the amdgpu files in sysfs
  (`shell/huginn_hwstats.py`, `Readings.card()`). For AMD cards, Performance: Automatic, Highest clocks or Quietest
  (`power_dpm_force_performance_level` auto/high/low), set through `huginn-system-settings gpu-level` (pkexec),
  kept in `/etc/huginn/gpu-level` and applied again when the card appears at start
  (`/etc/udev/rules.d/61-huginn-gpu.rules`). Readings and levels were tried on stand-in sysfs files only; the
  RX 9070 XT on Friday is the first real card.
- **Proton-GE in one click** (Games › Proton-GE; `apps/huginn_games.py`): asks GitHub for GloriousEggroll's newest
  `GE-Proton` release, downloads the archive and its SHA-512 sum, checks the sum, refuses an archive with anything
  outside its own folder, unpacks it (Python's `data` filter) into Steam's `compatibilitytools.d` (Flathub's Steam
  included), and lists what's installed with Update and Remove. Nothing changes until the download checks out; a
  half-done download is cleaned away. Tested against a stand-in server (good archive, wrong sum, no sum offered, an
  archive that reaches outside its folder, a release name that isn't GE's); the sandbox here can't reach GitHub.
- Sheets: a merged cell's outline no longer complains about cells that aren't merged (found by `ci-smoke`).

## Gaming, round three: Game Mode and less memory (2026-11-20)

Measured first: the installation drive in a virtual PC (one 1024×768 screen, software drawing), signed in and idle,
used about 1.3 GB (PSS over every process). The biggest were the shell (405 MB, much of it the software renderer's
pictures, which a graphics card keeps in its own memory), a MIDI synthesiser nothing used (163 MB), the session
daemon (85), the file chooser portal (82), the password prompt (76) and four small helpers (85 together).

- **Game Mode** (as SteamOS's): Steam's big-screen interface (`-gamepadui -steamos3`) on Valve's gamescope
  (Ubuntu's, from multiverse), filling the main screen (Settings › Displays) with the others dark, adaptive sync on,
  and Steam told it may offer its frame-rate, tearing and upscaling controls. Pick it on the sign-in screen
  ("Huginn OS Game Mode"), in Games (Game Mode, top right) or in the start menu's bottom row (the controller, where
  gamescope is installed). `huginn-session` now runs the desktop (`huginn-desktop-session`) or Game Mode
  (`huginn-game-session`) one after the other in the same signed-in session, so switching needs no password: the
  desktop writes `game` to `~/.local/state/huginn/next-session` and ends; Steam's Power › Switch to Desktop runs
  `steamos-session-select`, which writes `desktop` and closes Steam. Restart and Shut Down in Steam work through
  SteamOS's sentinel files. Steam from Flathub gets these helpers (`/usr/libexec/huginn-steamos`) in its own folder
  and on its PATH; Ubuntu's Steam on the system PATH. If Game Mode can't start (no Steam, no gamescope, or Steam or
  gamescope closing within 20 seconds), the desktop comes back and says why. Tested with stand-ins for gamescope,
  Flatpak and Steam (`session_test.sh`, 20 checks, including Flathub's PATH and the main screen); gamescope itself
  needs a real graphics card (its DRM extension), so the RX 9070 XT is its first real run.
- **HDR and Steam's performance overlay in Game Mode** (added the same morning): gamescope runs with `--hdr-enabled`
  and its WSI layer on (`ENABLE_GAMESCOPE_WSI`, `ENABLE_HDR_WSI`, `DXVK_HDR`), and Steam is told it may offer HDR
  (Settings › Display › Enable HDR, shown on an HDR screen). Games reach gamescope's HDR through its WSI layer: Ubuntu's
  gamescope package has it for the system; for Flathub's Steam the App Store adds Flathub's
  `org.freedesktop.Platform.VulkanLayer.gamescope` for Steam's runtime (Game Mode adds it too, in the background, if
  Steam came first), and Steam's sandbox is given gamescope's socket (`xdg-run/gamescope-0`). The overlay levels in
  Steam's quick menu › Performance come from `mangoapp` (Ubuntu's `mangoapp` package), run by gamescope
  (`--mangoapp`) and set by Steam through `MANGOHUD_CONFIGFILE`, kept in Steam's own folder so its sandbox can write
  it; it starts hidden. Each is used only where gamescope offers it (`gamescope --help`). Tested with stand-ins
  (`session_test.sh`, now 29 checks); whether a game inside Flathub's Steam really reaches HDR through Flathub's layer
  is for the PC to show.
- **Faster Windows games**: `ntsync` is loaded at start (`/etc/modules-load.d/huginn-ntsync.conf`, with
  `/dev/ntsync` open to games: `62-huginn-ntsync.rules`); Wine 11 and GE-Proton use it by themselves in place of
  esync/fsync. As SteamOS does, the kernel no longer slows down games that do split locks (`kernel.split_lock_mitigate
  = 0`), and background memory compaction, which shows as stutter, is off (`vm.compaction_proactiveness = 0`;
  `/etc/sysctl.d/60-huginn-games.conf`). Ubuntu already raises `vm.max_map_count`.
- **Making room while a game plays**: the compositor keeps `$XDG_RUNTIME_DIR/huginn/game-playing` while a game fills
  a screen (whether or not GameMode is on), and Game Mode keeps it all along. The local AI model (llama-server) is
  unloaded within five seconds, giving its memory and the graphics card's back (the next question starts it again);
  automatic updates wait until the game ends; the shell lets go of its windows' cached pictures, its JavaScript
  garbage and freed heap (about 50 MB in the nested session, logged as "a game has the screen").
- **Compressed memory (zram)**: a swap in RAM compressed with zstd, up to 8 GB (`/etc/systemd/zram-generator.conf`,
  `systemd-zram-generator`), with the settings that suit swap in RAM set once it's there (swappiness 180, no
  read-ahead). Huginn OS makes no swap on the disk, so before this there was none.
- **No more freezing when memory runs out**: earlyoom closes the program using the most when both memory and the
  compressed swap are nearly gone, leaving Huginn's compositor, shell, session daemon, portal and password prompt,
  Xwayland, gamescope and sound alone, and taking a browser's page processes first (`/etc/default/earlyoom`). For
  that, Huginn's own processes now give themselves names (`huginn-shell`, `huginn-sessiond`, `huginn-writer`…), which
  top and Monitor show too.
- **Less memory at idle**: Ubuntu's fluidsynth user service is off (Tempo runs fluidsynth itself; −163 MB); the
  password prompt loads its window only when polkit asks and lets it go five minutes after (`huginn_polkit.py`); the
  shortcuts agent, privacy watcher, automatic updates and accounts run as threads of one process
  (`huginn_helpers.py`: 44 MB in place of about 85).
- **Measured again** the same way on the rebuilt drive: about 1.04 GB in place of 1.30 GB (−256 MB, −20%), with
  /dev/zram0 (2.9 GB in that 3 GB virtual PC), /dev/ntsync, earlyoom running and fluidsynth not. The password prompt
  saved less than hoped (76 → 70 MB: most of it is Qt itself, which the agent needs while it waits).

## Controllers, a smaller image, and memory measured (2026-11-20)

- **Settings › Controllers** (`apps/qml/SetControllers.qml`, `apps/huginn_pads.py`): the game controllers connected
  now (the kernel's input devices a joystick handler took; motion sensors and touchpads left out), whether by USB or
  Bluetooth, which maker's, and the battery and charging where the controller reports it. Test draws the controller
  and lights each button, the D-pad, bumpers and triggers (how far) and both sticks (where they point, with their
  numbers, so a drifting stick shows) as they move, read straight from its event device; the face buttons wear the
  maker's marks (✕ ○ △ □, A B X Y). Looked at again every two seconds while the page shows. Pairing goes to Bluetooth.
  Tested on a made-up device list and battery (15 checks) and drawn in demo mode; a real controller is for the PC.
- **One kernel in the image**: the build kept the kernel it started with beside the one the upgrade brought (7.0.0-43
  and -44: images, modules, headers and initramfs). `purge_old_kernels` (`scripts/build.sh`) now takes out every
  kernel but the newest.
- **Memory, measured rather than guessed**: building the shell's search, emoji, clipboard and game bar panels only when
  opened saved nothing (the shell was 111 MB either way in the nested session: its memory is Qt and drawing, not those
  panels), so that change was taken back. The password prompt now also loads Huginn's look only with its window
  (70 → 64 MB while it waits, in the virtual PC). The rebuilt drive (one kernel) was booted in the virtual PC: it
  starts 7.0.0-44 and reaches the desktop and installer as before. KDE's portal and secret service (about 50 MB each in the virtual PC) start in the live
  session after the installer opens, not in the desktop session here, so they were left as they are.

## Testing on the PC, round three (2026-11-20)

From the testing on the PC and its problem report:

- **Code's languages and the local AI model wouldn't go in**: the drive and a fresh installation carry no package lists,
  so every package looked unknown ("Could not find package: golang-go"). `apps/huginn_packages.py` (new) fetches them
  first whenever they're missing or more than two days old, through PackageKit (`pkgcli refresh`, then `install`), or
  apt-get under one password prompt without it. Checked against Ubuntu's archive in the build root: from no lists,
  `pkgcli refresh` then finds golang-go and gopls.
- **Software Update said "Everything is up to date"** with no lists to look in. It now fetches them whenever they're
  missing or stale, asked or not, and if it can't it says so ("Couldn't look for every update", with why) in place of
  up to date. Its mark also comes to rest upright after spinning (it stayed tilted).
- **Huginn AI's model on this computer**: on the USB drive's live session every file is kept in memory, so a model
  filled it and the download was stopped to save the system; it now says to install Huginn OS first. After a download
  the model is started once ("Checking it starts…"): if the graphics card can't run it, it tries the processor and
  switches to it, and anything else shows the engine's own words.
- **Code**: right-click the files panel (empty space or the heading) for the project folder's menu: New File Here, New
  Folder Here, Open Terminal Here, Copy Path, Show in Files; folders and files get theirs (Rename…, Move to Trash). The
  toolbar is two islands, New File · Search · Terminal · Split, then Debug · Run, so a fast double click on Terminal
  can't land on Run.
- **Easel lagged while painting**: every pointer move updated the "x, y px" readout through Easel's one big signal,
  which made the Layers panel rebuild with its thumbnails each time (182 ms a painting step, measured with the whole
  window offscreen; 3 ms now). The readout has its own signal, and while a brush stroke goes on only the patch its new
  dabs touched (and the brush's outline) is drawn again on the canvas.
- **Settings › Storage** (new): the drive (apps, games, what apps share, everything else, free), every app you
  installed with the space it takes (the app and what it keeps in your home), biggest first, each with Uninstall
  (keeping or deleting what it saved), Remove Unused for runtimes left behind, and Steam's games from Steam's own
  records (Uninstall asks Steam). `apps/huginn_storage.py`; 13 checks.
- **An app just installed was slow to open the first time**: Flatpak sets up its sandbox and fontconfig reads every font
  on an app's first start. The App Store now does that quietly at low priority right after an install, the image's
  font cache is brought up to date last (`config/hooks/44-font-cache.sh`), and an app opened from the start menu or
  Search gets a tile in the dock with its starting ring at once (up to 25 s), not only once its window shows.
- **The App Store is in the dock** from the start (before Settings; docks set up before get it once).
- **Widgets**: right-click the desktop › Edit Widgets: each gets a button to take it off and arrows to move it, and the
  rest can be added from the list under them; Settings › Desktop & Dock › Widgets turns each on or off. New: Clock,
  Calendar (this month, today marked), System (processor, memory, drive), Now Playing (with its controls) and Photo (a
  picture from Pictures, a new one each hour), beside Weather, Privacy Report and Up Next. The desktop's menu also has
  Change Wallpaper… and Desktop & Dock Settings….
- **The control centre** is as tall as what's in it (it ran to the bottom of the screen), with you and Screenshot,
  Lock and Settings at the top, switches that light up when on (Dark wide beside Do Not Disturb when there's no night
  light), bigger sliders with their level, what's playing, the realm and the app menus in one card, and the
  notifications under them.
- **The dock's pop-ups** (an app's windows, the live island, names, the browser's tabs) sit above the dock again, not
  past the bottom of the screen; the part of their surface over the dock lets clicks through to it.
- **Japanese, Chinese and Korean text** showed as boxes: Noto CJK is in the image.
- **The pointer copies in a photo** of the control centre were the camera catching the pointer as it moved, not the
  screen. Looking for them turned up one real fault nearby, fixed: the HDR pass turned a line beside each damaged part
  a second time every frame. (`HUGINN_SOFT_POINTER=1` makes the nested session draw the pointer itself, for testing.)

## System Monitor, redesigned (2026-11-20)

Not a copy of another desktop's any more: Huginn's own, and easier to read. `apps/huginn_monitor.py` (new; the old
backend in `huginn_app.py` went) and `apps/qml/Monitor.qml`.

- **Five live cards** across the top: Processor, Memory, Graphics, Disk and Network, each with its number, a line
  under it (speed and heat, how much of how much, read and write, down and up) and its last two minutes. A card opens
  it in Performance.
- **Apps** (the start): what's running put together the way you think of it. An app and its helpers are one row with
  its icon (the browser's 17 processes are Huginn; a Huginn app by its name; a Flatpak by its sandbox; a Steam game
  by its own name, from Steam's records), unfolding to its processes. Then the session's helpers (Background), named
  and said what they do (the compositor, the shell, PipeWire…), then other users' and the system's (System, folded).
  Columns: processor (a share of the whole processor, so the rows add up to the card), memory (what each has to
  itself plus its share of what's shared, PSS), **graphics** (the share of the card's time, from the driver's
  per-process counters) and disk. Bigger numbers are tinted so they stand out.
- **Processes**: every process with its number, owner, processor, memory, graphics, disk and threads, sorted by any of
  them, yours or everyone's, each with the app it belongs to beside its name.
- **Performance**: the last two minutes large, with a key, then: the processor's model, speed now and top speed,
  temperature and each thread's use; what memory holds (in use, cache, free, available, compressed swap) and why the
  cache isn't lost; the graphics card's busy, video memory, temperature, power against its limit, clocks and fan; each
  drive (model, kind, size, how busy, reading and writing, how full each place on it is); each connection (kind,
  address, down and up, since it started). Under each, what's using it the most.
- **Doing something about it**: select a row for End App or End Process and More…; right-click for Pause or Resume,
  Run in the background (lower priority) or Normal priority, Show program location, Details and Force stop. Ending an
  app ends its helpers too. Search finds an app or a process by name or number.
- Read every two seconds on a thread of its own, so the window never waits; checked against this machine's /proc,
  in the nested session (real icons and grouping) and in a preview of a gaming afternoon, dark and light. The start
  menu finds it as task manager, processes or activity too.

## Startup programs, and apps running in the background (2026-11-20)

- **Programs set to start when you sign in now start.** Huginn's session never ran `~/.config/autostart`, so Steam's
  and Discord's "start with the computer" and Settings › Default Apps › Start-up apps did nothing.
  `apps/huginn_autostart.py` (new) runs from `huginn-session-apps` four seconds into the session: yours, and the
  system's own entries that are for this desktop and that Huginn doesn't do another way (its own password prompt,
  network, sound, the accessibility bus, KDE Connect on demand…). It follows the XDG rules (Hidden, GNOME's off switch,
  OnlyShowIn/NotShowIn, TryExec, the file conditions, delays) and starts each in a session of its own.
- **How heavy each is**, as Windows' Task Manager has it: a minute after sign-in, each program's processor time and
  disk reading (everything it started, found by its session) are added up: High over a second of the processor or 3 MB
  read, Medium over 0.3 s or 300 KB, else Low. Kept in `~/.local/state/huginn/startup.json`.
- **System Monitor › Startup**: each sign-in program with its switch, its impact badge, what it cost at sign-in and
  what it uses now, why one won't start (not installed, another desktop's, a terminal). More…: Details, Show where it's
  set up, Remove from sign-in (yours; the system's own can only be turned off, for you, the XDG way). Add an App… opens
  Settings › Default Apps. 22 checks, including a real run that measures a busy program High and an idle one Low.
- **Control centre › Running in the background**: apps still running with no window (closed to the tray: Discord,
  Steam; or watching: Mail). Click one for its window again; right-click for Open, Quit and Force Quit, or the × that
  shows on hover. Quit asks the app to close (Steam with its own `-shutdown`, so it closes cleanly); Force Quit stops
  it and what it started at once.

## Tray icons, lighter pop-ups, and a pass over the apps (2026-11-21)

- **Tray icons work.** Nothing in the session answered for the StatusNotifier tray, so Steam, Discord and the like
  had nowhere to put their icon when you closed them. The shell is now the tray (`shell/huginn_tray.py`: the watcher
  and the host), and those apps show in Control centre › Running in the background with their own icon, their own
  menu on right-click (with its submenus and checkmarks) and their own action on click. An app whose window you closed
  is matched to its tray icon by its process, or for a Flatpak by its sandbox, so it shows once.
- **The control centre, Today, the menus and the start menu are lighter.** Each covers the whole screen (so a click
  beside it closes it), and the compositor used to blur the whole screen behind it again whenever anything moved
  there — a video, a live wallpaper, a game. Now the shell tells the compositor where each pop-up's glass actually is
  (as it's drawn, sliding and fading), and only that is blurred (`look.rs`: `Backdrop`; the D-Bus `SetGlass`). Search
  still blurs the whole screen, on purpose.
- **A pass over every app, dark and light.** System Monitor's preview showed "NaN%" for its apps (a comment that ate
  half a line), and numbers that aren't numbers now show as "–" anywhere in it. Weather's week puts each day's low by
  the bottom of its bar, not halfway up. Settings' list scrolls to the page that's open (About, Users… were below it).
- **The top bar reads in the light appearance.** Its text floats on the wallpaper, and every realm's scene stays dusky
  in the light appearance, so its dark text was hard to see. The shell measures how light the wallpaper is under the
  bar (the realm's still, your picture, a made wallpaper's picture or scene, darkened as it is) and turns the bar to
  glass where the text wouldn't read: dark text on a dusky scene, light text on a bright picture.
- **Day stills.** Each realm now has a still of its light appearance too (`stills/<realm>-day.jpg`, painted by
  `scripts/make-live-wallpapers.py` with the light appearance's tints, as the shell gives the scene), shown where
  there's no graphics card (a virtual machine) instead of the night — which had left the light appearance's dark
  text on a dark desktop there.
- The shell's design preview opens the app menu with `--menus` again (it had stopped doing anything).
- Tray icons without a picture show their first letter (the shell's smoke test caught the demo's missing icons).

## Restore points, layouts on every screen, sync, and settings per game (2026-11-21)

- **Undo for updates: restore points.** Huginn OS now installs onto btrfs, in subvolumes: `@` the system, `@home` your
  files, `@snapshots` and `@swap` (the installer engine; zstd compression; the swap file made by btrfs itself). Before
  apt or Software Update changes anything, `huginn-snapshot` (`apps/huginn_snapshots.py`, run from an apt hook) takes
  a read-only snapshot of the system, at most one every ten minutes and never stopping apt; the newest six are kept,
  with the ones you make yourself and the installer's "Just installed". Settings › Software Update lists them: Go Back
  to This (through polkit, `org.huginn.snapshot`), then a restart. If the computer won't start, the start-up menu has
  "Huginn OS restore points": an initramfs script (`huginn.undo=N`) moves the system aside and puts a writable copy of
  the restore point in its place before anything is mounted. Going back never touches `@home`, and keeps what was there
  as `@before-undo-<time>` until you remove it. Encrypted installs keep a copy of each restore point's kernel in /boot.
  Tested on loop disks: the tool's 17 checks, the installer's btrfs steps, and the start-up menu's swap.
- **Snap layouts on every screen, and window sets (Super+Z).** Layouts opens for the window in front: six templates of
  parts (halves, thirds, the middle third, two thirds and a third, quarters, top and bottom) on any of your screens,
  and Fill the screen. Window sets remember where every window is on every screen under a name and put them all back
  later, starting the apps that aren't open. A part narrower than a window can be drawn is widened to its minimum size
  instead of cutting the window off (Writer in a third of a small screen). The compositor gained the new parts and
  `snap:<part>@<screen>` / `place:<screen>:x,y,w,h` on D-Bus; the panel is frosted like the other pop-ups.
- **Huginn sync (Settings › Sync).** Notes, Reminders and Huginn OS's settings, across your computers, in the same
  group as the browser's Bifröst sync (Favorites, Reading List, passwords, open tabs): the same key (in the keyring),
  the same folder you choose (Syncthing, Nextcloud, a network share, a USB stick), each device writing only its own
  sealed file, so nothing there ever conflicts. `apps/huginn_sync.py` carries the browser's sealing and merging
  unchanged (ci-smoke checks both read each other's files), runs from the session's helpers when something changes,
  and keeps both versions of a note changed on two computers at once (by the version each was changed from). A
  computer that joins takes the group's settings; screens and hardware settings stay with their computer. Pairing keys
  (HB1-/HB2-) work both ways between Settings and the browser.
- **Volume per app.** Under the control centre's sound slider, Apps lists everything playing sound with its own slider
  and mute (PipeWire through pactl).
- **Settings per game.** Frame-rate cap, FSR upscaling, GameMode and, for Steam games, the Proton version, kept for each
  game and applied however it's started (a small `huginn-game` wrapper in Steam's launch options, written into Steam's
  own settings only while Steam is closed).

## A full install tested, dictation, earlier versions of files (2026-11-21, later)

- **A whole install, tested start to finish.** The new ISO's system was installed by the installer engine onto a
  virtual disk, started in a virtual PC (btrfs root in `@`, GRUB finding it, the desktop and the Welcome tour), then
  sent back to its "Just installed" restore point through the start-up menu's entry: the system came back as it was,
  what had been there was kept as `@before-undo-…`, and the finishing service recorded it. Two fixes came out of it:
  apt's restore-point hook ran inside the installer (an extra, half-installed restore point, with the live session's
  kernel named), so it now stays quiet while Huginn OS is being installed (`HUGINN_INSTALLING`); and a restore point
  names a kernel that's actually in its /boot.
- **Dictation (Super+H).** Talk, and what you say is typed where you're typing (`apps/huginn_dictate.py`). It listens
  through PipeWire and ends by itself after a pause (or Super+H again, or Done in the live island), then whisper.cpp
  turns it into text on this computer and it's typed in as the emoji picker types. whisper.cpp's `whisper-cli` (MIT,
  v1.9.5) is built into the image for any processor with AVX2: one 3 MB program. Its speech models are downloaded
  when chosen in Settings › Keyboard & Mouse › Dictation (Quick 142 MB, Balanced 466 MB, Accurate 547 MB), checked
  against whisper.cpp's published SHA-1, into the folder Clips also uses for captions.
- **Earlier versions of your files.** Every hour (a system timer) `huginn-snapshot home` takes a read-only snapshot of
  `@home` into `/home/.versions` — inside it, so each person reads their own files with their own permissions — and
  thins them: every one from the last day, then one a day for a week, fewer when the disk is short. The installer
  makes `~/.cache`, Steam's folder and Flatpak apps' data subvolumes of their own, so snapshots never hold on to a
  deleted game. Files: right-click › Earlier Versions…, with Open and Put Back a Copy (nothing is replaced).
- **Calendar and Contacts in Sync**, by event and by card; Calendar and Contacts now take in changes from outside
  (another computer, another window) whole, not only additions, so nothing removed elsewhere comes back.
- **What's new for 0.4**, after updating: layouts, dictation, earlier versions and sync. The first tour mentions
  Super+Z and Super+H.

## Ideas from Googlebook, done Huginn's way (2026-11-21, evening)

- **Look Up (Super+A)**, like Circle to Search: the screen freezes, you circle or drag over anything (or click on
  words), and its words are read on this computer with tesseract (as Scan uses). Copy Text, Translate (opens
  Translate), Search the Web (in Huginn), Copy or Save Picture, or ask Huginn AI about it. The picture comes from the
  compositor's Capture before the window shows (`apps/huginn_lens.py`, `Lens.qml`); copying goes through wl-copy, so
  it stays after the window closes. Also on a screen corner.
- **Dictation, tidied.** Settings › Keyboard & Mouse › Dictation › Tidy it up: what you said goes through Huginn AI
  before it's typed (punctuation, paragraphs, no filler, lists where you listed things), like Googlebook's Rambler.
  On this computer with a local model; what was heard is typed if it can't.
- **Summaries in Files.** Quick Look on a document, PDF or text file has Summarize (Huginn AI); summaries are kept
  until the file changes. `Files.doc_text` reads Word, OpenDocument, PowerPoint, PDF, HTML and text.
- **Notification history.** The Control Centre's History: every notification of the last week, grouped by day.
  Clear all now empties the list and keeps the history; Settings › Notifications › Keep a history turns it off.
- **Screen corners.** Each corner of your screens can open the Overview, show the desktop, open the start menu, the
  Control Centre, Today, Search or Look Up, start the screen saver, or lock. Only the outer corners of all your
  screens together count, so crossing from one screen to the next never sets one off. (The old top-right hot corner
  carries over.)
- **Screen savers.** The time (drifting a little every minute), your photos (crossfading, from Pictures, screenshots
  left out) or the realm's scene, after 1–30 minutes left alone and before the screen dims; never over a film, a game
  or while an app keeps the screen on. The session daemon starts it (org.huginn.Shell.Key "saver"); Settings ›
  Appearance has a Preview.
- Huginn AI's new places (Dictation, Files, Look Up) each have their switch in Settings › AI › Where it shows, and a
  one-shot call (`huginn_ai.ask_once`) for tools without a window of their own.

## Shortcuts at a glance, live captions, the wallpaper's colour (2026-11-21, afternoon)

- **Hold Super to see every shortcut.** The compositor notices Super held on its own for 0.7 s (`sheet_later` in
  `input_handler.rs`) and tells the shell (`keys-show`); letting go, another key or a click hides it, and that Super
  no longer opens the start menu. The sheet (`KeysSheet.qml`) reads Settings › Keyboard Shortcuts as they are
  (`huginn_system.shortcut_sheet`), with your own shortcuts last, grouped into as many columns as the screen takes. It
  takes no clicks and no keys, so a shortcut pressed while it shows works. Settings › Keyboard Shortcuts › Hold Super
  to see them all turns it off.
- **Live captions (Super+Ctrl+L, the Control Centre, Settings › Accessibility).** `apps/huginn_captions.py` reads what
  the speakers play (PipeWire's monitor of the default output: `pw-record` with `stream.capture.sink`, which the
  privacy dot doesn't count as the microphone), cuts it where the speech pauses or every 5 s, and has whisper-cli
  write each piece out with the quickest of dictation's models (greedy, no second tries, the last words as its
  prompt); pieces that wait meanwhile go together, so it never falls far behind. Whisper's stock lines for music
  and silence are dropped. The shell (`huginn_livecaptions.py`) runs it while Settings says captions are on and shows
  the last two lines in `CaptionBar.qml`: a dark bar over everything (full-screen games and films too), dragged
  anywhere and kept there; only the bar takes the pointer. Text size, model and Put Back are in Accessibility.
- **Accent colour from the wallpaper.** Settings › Appearance › Accent colour: the realm's, or From wallpaper.
  `huginn_shell.wall_accent` reads the wallpaper small (a 48-pixel-wide decode) and finds the hue its vivid,
  middling-bright parts are most about; `accent_colour` makes that bright enough for the dark text on it in dark
  mode, deep enough for white text in light mode (contrast 5:1 and 3.6:1). A picture, a live wallpaper's picture or
  scene, or the realm's still; a grey one keeps the realm's. Every process works it out the same way (cached by the
  picture's time), so the shell and Settings change together, and each app keeps its own colour.
- What's new (0.5) shows these after an update; the first tour mentions holding Super.

## Every app gone over (2026-11-21, evening)

How it was checked, so it can be done again: a harness (not in the kit) loads each app with its sample content and
(1) checks every `Backend.x`, `Settings.x`, `Theme.t.x` and glyph name its QML uses against the Python object behind
it, and every menu item against the window's functions; (2) presses everything clickable for half a minute, every
Settings page included, collecting QML errors and Python tracebacks. The shell's QML got the first check too.

Bugs it found, fixed:
- **Slides: the resize, line-end and turn handles did nothing.** Inside the handles `layer` meant the item's own
  `layer` property, not the slide layer's id (renamed `slideLayer`).
- **Settings › Keyboard & Mouse: adding or removing a keyboard layout failed** (a list from QML reaches a `QVariant`
  slot wrapped; `setKeyboard` now unwraps it).
- **Rows that close their own sheet** ran the rest of their handler in a context that was gone, so the action never
  happened: Contacts' and Passwords' and Money's and Feeds' recent-file import, Easel's New from a preset size, Code's
  Open Folder from the list, Mail's move-to-folder, Translate's language choice, Settings › Online Accounts' Sign In
  Again.
- Code: This File's History showed the whole project's (`relOf` didn't exist), and errors when the last file closed.
- Media Player: a video opened from Files didn't play, the next one didn't follow, and there were no keys at all.
- Music: clicking a row moved the "now playing" mark without playing; searching changed which song Next went to.
- Photos: no keys at all (← → Esc now browse). Terminal: closing the last tab raised errors; Money, Clock, the
  text boxes' focus warning. Menu items that were hidden because their function was missing now work: Terminal ›
  Find, Monitor › Your programs / All programs, the office apps' Send by Mail.

Added where an app was missing what such an app has:
- **Clock: alarms** (`apps/huginn_alarms.py`), rung by the live island with Stop and Snooze whether or not Clock is
  open, with a sound that repeats until stopped (a finished timer rings the same way now); your own world-clock
  cities; timer lengths you type.
- **Calculator:** scientific keys and functions (powers, roots, trig in degrees or radians, logs, factorials, π, e),
  implied multiplication, copy and paste, history kept between openings.
- **Media Player:** keys for everything, speed, repeat, subtitles from a file beside the video, carrying on where a
  long video was stopped, dropping files on the window. **Music:** each file's own tags and length (ffprobe, in the
  background, kept), shuffle, repeat, a queue that survives searching.
- **Terminal:** selecting with the mouse (word on double-click), copy of the selection, Find, text size.
  **Photos:** a slideshow. **Podcasts:** a sleep timer. **Writer, Sheets, Slides:** Send by Mail as PDF.
- Scan and Clips open about half a second sooner: OpenCV is brought in when first needed (`huginn_lazy.py`).

## The desktop, loosened (2026-11-21, night)

- **Widgets anywhere.** While editing, a widget drags to any spot; it's kept as parts of its screen
  (`Settings.widgetPlaces`: kind → screen, x, y), so it survives a change of resolution, and the shell draws one
  `Widgets { only: [kind] }` per placed widget on its screen (a widget whose screen is gone waits on the main one).
  With several screens a button sends it to the next. The column on the main screen holds the rest.
- **The start menu searches everything.** Typing asks Search's own data (`SearchData.find`, 140 ms after the last
  key) and lists an answer, Settings pages and files under the apps; arrows and Enter work through both.
- **Files on the desktop.** `Stacks` (huginn_stacks.py) reads and watches the Desktop folder; `DesktopIcons.qml` lays
  the files on a grid from the top right, keeps where each was dragged (`desktop-icons.json`), drags them out as
  files and takes files dropped in. The desktop's menu gained New Folder, and a file's own Open / Show in Files /
  Move to Trash.
- **Quick tiles you arrange** (`Settings.quickTiles`, eight kinds) in the Control Centre.
- **A dock on every screen** (`Settings.dockEverywhere`): the other screens show stand-in docks, and the one real
  dock (whose islands, live island and stacks open over it) trades places with a stand-in the moment the pointer
  reaches it. Not yet tried on real second and third screens: the nested test session has one.

## The top bar as islands (2026-11-21, late)

Concept "M6" from the desktop mockups. `TopBar.qml` draws three `Glass` cards behind what it already held (orb and
date; the app and its menus; status), and the bar grows from 30 to 40 px (`shell.barH`) so they have air.
`LiveIsland` gained a `slim` form (one line, no buttons, 28 px) that sits in the middle of the main screen's bar;
`LivePanel` hangs under it (`fromTop`) from a top-anchored surface whose input region is just the panel.
`Settings.barStyle` ("islands" | "plain") and `Settings.liveAt` ("top" | "dock") choose; with "dock" the island and
its panel are where they were, at the dock's right end. A filled app sharing the bar's row ("M8") was built, tried and turned down (off: `SHARE_BAR_ROW` in
`apps/huginn_menu.py`); how it works, should it come back: `GlassWindow` apps
tell the shell they can (`org.huginn.Shell.Lift`), the shell passes their ids to the compositor (`DockLayout`:
`liftApps`), and `maximize_request` lets those windows reach up behind the bar. The shell writes where its islands end
to `$XDG_RUNTIME_DIR/huginn/bar.json`; `AppMenu.bar` watches it and `GlassWindow.lifted/topY/liftLeft/liftRight`
place the title island (now just the three buttons) and the tool island in the row; each app's own top islands use
`win.topY`. The bar's surfaces take the pointer only on their islands (`Status.setInputRects`), so the app's islands
between them are clickable, and the live island goes `tiny` meanwhile.

## Huginn, the browser

Inside the Huginn repository (this kit is its `os/` folder) the image ships the repository's own browser. A kit used
on its own ships Huginn from `vendor/huginn` (the commit is in `vendor/huginn/SOURCE`); to move it to a newer Huginn:
`scripts/update-huginn.sh /path/to/Huginn`, then rebuild.

- Installed to `/usr/share/huginn`, started by `/usr/bin/huginn`, and set as the default browser.
- It uses the system's Python and Qt WebEngine (`config/package-lists/50-huginn-browser.list`), not a
  private copy fetched with pip, so engine security fixes come with system updates.
- The per-user installer (`Install Huginn (Linux).sh`) is left out of the image.
- Sandbox: Ubuntu blocks unprivileged user namespaces for programs without an AppArmor profile, and the
  browser engine needs them. `/etc/apparmor.d/huginn` grants that to `/usr/bin/huginn`, which is why the
  launcher is a Python script and not a shell wrapper. A live session loads no profiles, so
  `casper-bottom/98huginn_live_userns` lifts the block there (Ubuntu's own live images do the same).
- Huginn's own "make me the default browser" check only looks for a per-user install, so inside
  Huginn OS that setting is not shown; the system default already points at Huginn.

## Animate, the pro round (2026-12-03)

Asked for: "catch the animation app up to the other pro apps, but make it accessible": easy to pick up, for artists
and storytellers making cartoons, anime and other media. Four modules now: `huginn_animate_doc` (the file, version 2,
and what any frame shows), `huginn_animate_fill` (the paint bucket), `huginn_animate_export`, `huginn_animate_starters`
(the start screen's sizes and scenes); `huginn_animate` is the app and the stage.

- **Easy to pick up.** A start screen: sizes made for what you're making (Anime & Cartoons draws on twos with onion
  skin on; Game Sprite is small at 12 fps; Storyboard has a camera ready), four starter scenes that already move
  (a bouncing ball, a title card, a face whose eyes are a looping symbol, a storyboard with beats as labels and a
  camera pushing in), recent files. Make It Move: ten ready-made motions (fade, pop, slide, drop and bounce, hop with
  squash and stretch, float, pulse, spin, shake) for what's chosen or the whole layer, as ordinary keyframes to change.
  A hint line says what the tool in hand does; four first-run tips; easing named for what it looks like (Steady,
  Speed Up, Slow Down, Smooth, Wind Up, Overshoot, Bounce, Spring, Your Own) and drawn as curves.
- **Drawing.** The brush feels a pen tablet's pressure and tapers a mouse line's ends; smoothing steadies it (each
  point drawn part of the way to the pointer, catching up where it lifts). Variable width is one filled outline
  (`stroke_outline`), so a faded stroke doesn't darken where it overlaps itself. The paint bucket rasterises the lines
  (every visible layer's, or just this one's), closes gaps (none, small, medium, large), floods with OpenCV, grows the
  colour back under the lines, and traces it into a path with holes (eyes stay open), put behind the lines; clicked
  again, it recolours. The pen makes curves (click for corners, drag for curves, click the start to close). Eyedropper
  (Alt-click with the brush too); side handles stretch one way; flip; zoom (Ctrl+wheel), pan (wheel, Space or middle
  drag, the hand), fit.
- **Time.** A run of frames chosen by dragging; copied and pasted, emptied, removed, reversed, held on ones, twos or
  threes; keyframes dragged along (Alt: a copy). Keyframes left only repeating the one before are tidied away.
  Labels on frames (story beats). New Drawing (D) steps on by the drawing step to an empty keyframe. Folders (hide,
  fade, lock what's in them), layer opacity. Sound layers: ffmpeg reads a waveform per frame for the timeline; Qt
  Multimedia plays them in step; video exports mix them in (adelay, volume, amix). Onion skin is blue before and orange
  after (told apart without red and green), how many each way.
- **Motion.** Move tweens can follow a motion path (drawn with the path tool; the shape rides the path, carried by how
  far off it each end is; Turn Along Path); Morph tweens resample both outlines to 96 points and line them up so the
  morph doesn't twist (drawings pair by id, then in order; any left over fade). Symbols: F8 turns a choice into a
  library symbol with an instance in its place; double-click goes inside (its own timeline, drawn round its middle);
  an instance loops, plays once or holds, from any of its frames, and keeps its own time across the keyframes it's moved
  in. Never placed inside itself; drawn at most six deep. The camera is a layer of keyframes ({x, y, zoom, rot}, zoom
  tweened at an even pace): its frame on the stage, Camera View to see through it, every export through it.
- **Out.** MP4 and WebM with sound, GIF (Pillow when there's no ffmpeg), animated WebP and APNG, animated SVG (each frame
  a group shown in its turn), PNG frames, and sprite sheets: a near-square grid, a JSON in the common "frames" hash
  layout, and a Godot 4 SpriteFrames .tres (res:// path when it's inside a Godot project). See-through backgrounds,
  sizes from 25% to 400%, or only the chosen frames.

Tests: `animate_pro_test.py` (98) beside `animate_test.py` (34).

### Lip sync (2026-12-03, later)

`huginn_animate_lipsync`: a mouth shape for every frame of a line of dialogue, from the sound itself (no speech
recogniser: works in any language, Japanese included). Each frame is measured: loudness against the line's own quiet
and loud, zero crossings and the share of energy above 3.5 kHz (hissed or voiced), and for voiced frames the first
two resonances from an LPC fit (order 18 at 16 kHz, roots with bandwidth under 500 Hz). F1 says how open (ah high,
ee and oo low), F2 how far forward (ee high, oo and oh low), both against the speaker's own range. Cartoon: Rest, M B
P, Ee (also s, t, k), Eh, Ah, Oh, Oo (also w), F V. Anime: Closed, Half, Open by loudness. A pause of up to three
frames inside speech is the lips closing; anything else lasts at least two frames (the drawing step, on twos or
threes) so mouths don't flicker.

The mouth is a symbol whose frames are its drawings; their labels say which is which (Huginn's names, Preston
Blair's AI, E, O, U, WQ, etc, FV, MBP, rest, or Closed/Half/Open), otherwise they're taken in order, and shapes it
hasn't got take the nearest it has. Make Cartoon Mouths / Make Anime Mouths add a labelled set, placed and chosen.
Lip Sync (from the chosen symbol, the sound layer's menu, or the file menu) reads the sound in the background,
moves the mouth to a layer of its own if it shared one (keeping how it moved), and writes keyframes from where the
sound starts: the instance set to still on the shape's frame, tweened along if the head was moving there; after
the line, as it was. One undo step. Tests: `animate_lipsync_test.py` (31), against synthesised vowels.

A note for test harnesses: a signal sent from a Python thread while a test waits in a nested `QEventLoop` inside a
timer callback isn't delivered there (the app itself is fine). Drive a window with timers that return, as
`real_lip`-style checks do, when a background job has to finish.

## Tempo's sound editor (2026-12-03, later)

Tempo edits one recording on its own as well as making songs, so Audacity isn't needed. It opens from Open With ›
Tempo on a sound file (`huginn_app.py tempo <file>`: sound files go to the editor, MIDI and films into a song as
before), the wave button in the toolbar, Open a Recording… / Record Something New in Make music, or Edit the Sound…
on a song's recording (Done writes `<name>-edit-NNNNN.wav` beside it and points the region at it, one song undo).
Music stays the player for sound files (mimeapps.list now names it for wav, m4a, opus and the x- types too).

- **The document** (`apps/huginn_tempo_edit.py`, no Qt): a piece table, as Audacity keeps blocks. The sound is
  (chunk, offset, frames) pieces of chunks that never change; cut and paste only rearrange pieces, an effect makes new
  chunks for what it changed, and undo is the list as it was (200 steps). Chunks past 256 MB of new sound are written
  to `~/.cache/huginn/tempo/editing/<pid>-<id>/` and read through numpy memmaps; a chunk nothing refers to any more is
  deleted (weakref.finalize), the folder goes when the editor closes, and folders left by a crash go after a day.
  Everything is 48 kHz float, one or two channels; the file's own rate, format and bits are kept for Save. Each chunk
  keeps a summary (min, max, sum of squares, sum per 256 frames), so drawing, peaks, levels and the noise floor of an
  hour of sound never read the sound itself. Labels move with the sound around them.
- **Effects** run a minute at a time with some sound either side (filters settle; the joins are exact), so an hour is
  never all in memory; where a filter's change meets untouched sound, 4 ms crossfades. Each is worked out in a thread
  (`Doc.prepare`) and kept on the window's thread (`Doc.commit`, refused if the sound changed meanwhile).
  - Noise: spectral gating against a profile (learned from a selection, or the quietest tenth of the frames of six
    15-second windows), held open ±2 frames, smoothed across bins and frames.
  - Clicks: linear prediction (order 20) forwards and backwards per 2048 frames; a click is where both miss by more
    than 4–16× their usual miss, and nothing nearly as big is within 10 ms (a voice's own pulses are); filled by
    least-squares autoregressive interpolation.
  - Hum: 50 or 60 Hz found from a 1.5 Hz-resolution spectrum (the three clearest of five harmonics standing 8 dB over
    3–12 Hz either side, and loud enough to hear), notched 2.5 Hz wide at each harmonic, zero-phase.
  - Clipping: flat runs of 3+ samples redrawn by a cubic spline through the samples either side, then everything
    brought under −1 dB. Esses: the band above 5.5 kHz split off without a phase shift and turned down only while it
    is most of the sound and above 12 dB under the voice's usual level.
  - Loudness (ITU-R BS.1770, streamed with filter state) then a look-ahead true-peak limiter (the attenuation's
    release as a running maximum in log space, so it's vectorised), checked and corrected once.
  - Clean Up Voice: centre, rumble out (70 Hz), hum if any, clicks, noise lowered by as much as the floor needs to
    get under the use's quiet once the loudness is raised (within the strength's limits), esses, a gentle compressor,
    loudness. One undo step; it says what it did.
  - Also: rumble, centring, shorten pauses (pieces only, labels follow), bleep, gain, normalise, fades, compressor
    (Tempo's), limiter, tone, telephone, speed (polyphase, exact block joins), tempo and pitch (Tempo's phase vocoder
    twenty seconds at a time, joins crossfaded), reverse, repeat, echo, reverb, tone/noise/silence, and the
    spectrogram box (STFT gain inside the box, soft at its edges).
- **The check** (`Doc.check`) listens in its own background lane (it never holds up an edit) and gives each problem
  with its fix, against the use chosen (podcast −16 LUFS, video −14, audiobook −19 with peaks under −3.5, radio and
  TV −23, music −14).
- **Recipes**: the effects used are kept as steps; saved to `~/.local/share/huginn/tempo/recipes.json`, run on the
  recording or on many files (each saved into `Cleaned/` beside it, never over anything; originals untouched).
- **On screen** (`apps/huginn_tempo_editor.py`, `apps/qml/TempoEditor.qml`, loaded over Tempo's window while
  `Backend.editor.open`): `WaveView` paints the waveform (min/max with the RMS inside, a lane per side) and the
  spectrogram (mel rows, warm colours) as numpy rasters, and the samples as joined dots below 2.5 frames a pixel;
  the selection, cursor, playhead, labels and box are QML over it. Playback is a QAudioSink fed a block ahead;
  recording a mono QAudioSource put in at the cursor when it stops. Tempo's own keys are off while it shows.
- Tested: `scripts/tests/tempo_edit_test.py` (99: pieces, undo, labels, spilling to disk, every format in and out,
  hum, noise, clicks, clipping, loudness and peaks, fades, a minute-at-a-time filter against one run, pauses, time and
  pitch, esses, telephone, echo, reverb, makers, the box, Clean Up Voice, the check, recipes, batches),
  `scripts/tests/tempo_editor_ui.py` (43, in the window).
- Screenshots in an offscreen run: the launcher's own `--shot` timer quits the app, which closes the editor; set
  `HUGINN_SHOT_DELAY` high when driving it.

## A polish pass, as a game studio would meet it (2026-12-04)
Every app opened for real in an empty home (`apps_real_check.py`, all 57: all open, none says anything but the
missing sound server of the test root). Each first screen was looked at, along with the desktop (start menu, search,
control centre), the installer at small screen sizes, every installer step at 1280 × 720, the Store's kits, Godot
Manager, Games, Settings › Graphics, Controllers and Displays, a Godot project in Code, and the main apps in light.
What was found and fixed:
- **Godot Manager's first screen** was a line of grey text. It now has a proper empty state: "Get Godot to start"
  with Download Godot and Add a Project… (once a Godot is here: "No projects yet", Open Godot and Add a Project…).
  The Installed page's empty state matches it.
- **The Store's game kit** now starts from Huginn's own Godot Manager ("Godot · Built in", any version, .NET too)
  instead of adding Flathub's Godot beside it. It adds Blender, and offers Tiled for 2D maps and levels (unticked).
  A kit's unticked extras no longer keep it from saying "All here".
- **Contacts, empty**, said "No contacts yet" in small text at the top beside an empty A–Z index. It now has the
  same empty state as the other apps (New Contact, Import…) and hides the index until there's someone to index.
- **Fonts** drew the sample sentence in every font, so math and symbol fonts (the TeX fonts matplotlib brings in,
  Noto Symbols, emoji) showed nonsense. A font that can't set English now shows some of its own characters: its
  letters when it has a script of its own (Arabic shows Arabic), its symbols otherwise. Tall math pieces stay in
  their row.
- **The installer on small screens.** It's laid out for 1000 × 680 and was cut off below that, which is what a
  virtual machine shows before its drivers (800 × 600). It now starts again scaled to fit. On short screens such as
  1280 × 720, the welcome page's two choices and the help panel draw tighter, so they end level with the language
  list instead of running into the card's edge.
- **Clock** opened just too short for its six cities, so "Add a City" was cut in half; it opens 50 pixels taller.
- **Archives' empty-state box** had its zip running through the lid; it now runs down the box, with the pull below
  the lid.
- **The desktop preview** (the showcase screenshots) drew the App Store in the dock and start menu as a plain line
  icon; it uses its own icon now.
Looked at and fine as they are: the other first screens, Settings' gaming pages, Code with a Godot project, Games,
the start menu, search and the control centre, light mode. Not changed: Disks lists this test machine's virtio drives
as several "Internal Drive" cards (a real PC's drives carry their make and size).
Tests: `store_ui.py` (the kit's new contents, 20 checks), `storefront_test.py`, `godot_manager_test.py`,
`installer_dock_test.py`, `installer_gaps_test.py`, `desk_test.py`, `desk_icons_ui.py`; Fonts, Contacts and Godot
Manager fuzzed (300 calls each, nothing raised).

**Icons: the pro apps and Machines brought in line** (`scripts/make-icons.py`, `tokens/tokens.json`). The everyday
icons are each one bold object in the app's colour with white details. Some of the pro apps' weren't, and stood apart:
- Tempo was a waveform over a keyboard whose black keys came out white: now a metronome, pendulum swinging.
- Animate was three balls over what read as a computer keyboard: now one ball bouncing, its earlier frames trailing
  behind it as an animator's onion skin, its shadow under it.
- Machines was two pale monitors: now a cube (a machine in a box) with a prompt on its face. Its colour is a fuller
  blue (#5C8DF6 / #2B58C4, from a washed-out #7DA2D6), which its window's glow follows.
- Easel's paint dabs were faded; now solid. Godot Manager, a dull stack of bars, is now a stack of cards with a
  download on the front one. Code and Clips already matched.

The Huginn theme's graphics-category icon follows the new Easel. The theme's balanced power profile icon was out of
date with its source and is redrawn from it. `icon_coverage_test.py` passes (16).
Not right: a full run of make-icons.py fits the shared pictures twice for the theme's device and status icons (the app
pass changes PICS in place), so only `--only <app>` was used for the apps, and the theme was left as committed.

**Names for the flagship apps** (chosen: the flagships get names, everyday apps keep plain ones, as macOS does with
Safari and Xcode beside Mail and Notes). Forge (was Code), Flipbook (Animate), Valhalla (Games), Bifrost (Phone, the
bridge to your phone), Muninn (Backup: Huginn's twin raven, memory), Lookout (System Monitor; first called Pulse, changed since Linux people hear PulseAudio), Hangar (Machines). Easel,
Clips and Tempo already had names. Only what people see changed: window and top-bar names, the launcher entries,
help pages, the app menu, notices, and every place one app names another ("paired in Bifrost", "opened in Forge").
App ids, file names, settings and D-Bus names are the same, so nothing anyone has saved moves.
- Each renamed launcher entry keeps its old name and its job among its search words (search "code", "backup" or
  "system monitor" and the renamed app comes up). It also says what it is (`X-Huginn-Job`, also its GenericName).
  The start menu shows that job in small type under the name ("Forge", then "Code Editor"); the app's island and
  search results already showed it.
- Left as they were: "games", "code" and "phone" as ordinary words (Store categories, Settings › Games, "Send to
  Phone", Writer's Code style, "Add a Code" in Authenticator), and other products' names (VS Code's folders).
- The desktop preview has Forge and Valhalla in its start menu.
Tests: animate (34), animate_pro (98), backup_inside (7), installer_dock (62), installer_gaps (29),
messages_services (27), phone (108), store_ui (20), desk (33), desk_icons_ui (11), code rounds 12 (46) and 13 (51),
signin (149), greeter (52); round 9 150 of 151 (matplotlib building its font cache on the first run after a restart,
as before). The renamed apps all open for real, quiet. Not checked against trademark registers.

**Named apps, said plainly wherever they're met.** The worry with names is everyday people not knowing what Muninn
is when their files are gone. So the plain word sits beside the name wherever someone new might meet it:
- *The desktop.* The dock's tip reads "Muninn · Backup · open"; the window switcher shows the job under a named app,
  and an app's windows island beside its count. The overview's search finds windows by the job too. (The start
  menu, the app's island and search results already showed it.)
- *Other apps' first mention.* "paired in Bifrost (Phone)", "Open Muninn (Backup) to see why", "in Valhalla (Games)",
  "Forge, the code editor".
- *Settings.* Its sections keep their plain names. Searching it for a job ("backup", "phone", "games", "task
  manager", "virtual machines") finds the plain word first ("Backup", done by Muninn) and opens the app. Storage
  has a Backups row and Bluetooth a "Your phone" row, each naming the app with its job.
- *Notices lead with what happened.* A scheduled backup that failed used to say nothing at all; now it says
  "Backup failed" with why and "Open Muninn (Backup) for more". A week with the backup drive away says "No backup for
  N days" (once a day at most).
- *The Welcome tour* has a step of its own, "Some apps have names": the ten named apps, each with its job.
Test: `named_apps_test.py` (24). desk (33), desk_icons_ui (11), glass_islands_ui (31), devices (75),
ubuntu_move_ui (17), phone (108), messages_services (27) pass; Settings, Welcome and Messages open clean.

**Forge and Files, round fourteen: studio version control** (new `apps/huginn_vcs.py`; `apps/huginn_code.py`,
`apps/qml/Code.qml`, `apps/huginn_app.py` (Files), `apps/qml/Files.qml`, `apps/huginn_vscode.py` (a setting);
`scripts/tests/code_round14_test.py`, 58 checks, with `scripts/tests/fake_p4.py`). Game art doesn't fit in plain Git,
and many Unreal studios use Perforce.
- *Git LFS* (git-lfs was already in the image). The Changes panel has a Git LFS row.
  - *Setting it up* offers what to keep for the project: Unreal's .uasset and .umap, Godot's binary scenes,
    pictures, sound, models, and Easel, Flipbook and Tempo files. Each row is ticked when the project has some, and
    the ones nobody can merge are marked lockable.
  - *The row* says how many files LFS keeps, how many are only a pointer (with Download), and how many are locked.
- *Locks.*
  - A lockable file someone else has locked opens read-only, and the status bar says "Locked by bob".
  - One nobody has opens editable (Git LFS keeps such files read-only until locked), and starting to change it
    locks it for you. Saving locks it at the latest.
  - Changed files carry their lock in the list. Hovering one gives Lock or Unlock, and the lock button lists
    everyone's locks (let go of yours, break someone else's).
  - Git LFS itself refuses to let go of a lock while the file has changes not committed.
- *Perforce* (Huginn doesn't include p4: it comes from perforce.com, and Forge says so in a folder that looks like a
  workspace).
  - A folder inside a workspace (`p4 info`) gets Perforce's panel instead of Git's: the workspace and stream, what's
    checked out (who else has each open, locks, numbered changelists), Submit with a description, Get Latest, and
    Reconcile (what changed without Perforce being told: look first, then open them).
  - Files are read-only until checked out, as p4 leaves them; Forge opens them editable and checks one out when you
    start changing it.
  - A file someone has open exclusively (+l) says "bob has Hero.uasset checked out, and only one person can".
  - Diff against the depot, lock, unlock, revert (asked first).
  - p4 is spoken to with `-G` (marshalled records), so nothing is parsed out of messages meant for people.
- *Claiming on edit* is a Forge setting, "Check out or lock a file when you start changing it", on by default.
- *Files.* In a Perforce workspace, or a repository with lockable LFS files, a file someone has shows a small lock:
  in the accent colour when it's yours, red when it's someone else's, with who when you point at it (a list row says
  it in words). Right-click: Lock or Check Out, Unlock or Revert If Unchanged.
- *Speed.* Version control is asked on a worker thread, and every asking is numbered, so a late answer never covers
  a newer one. Its news has its own signal, so open tabs aren't stirred. The repository is found on disk rather than
  by starting git: round eleven's timing showed that starting programs from a thread while a long file opens is
  felt. LFS's file list is counted at most every 30 seconds between saves.
- *Checked against stand-ins.* The real git-lfs 3.4 talked to an LFS server written in the test (the batch API for
  uploads and downloads, and the locking API, with two people telling themselves apart by a header): set-up, push,
  a clone that skipped the large files and downloads them, locks both ways, refusals, editor guards, Files' marks.
  Perforce is a stand-in p4 holding a depot and two workspaces, in -G's format.
  - Not tried: a real Perforce server, or a real LFS host (GitHub, GitLab). Real p4 may word a few messages
    differently from the stand-in; the exclusive-file message is matched on "exclusive" and "already opened".
- Round eleven's long-file check now asks whether the file was coloured lazily rather than whether colouring is
  still going: on a busy machine the slices could all be done before it looked, and the last commit's code failed it
  too.

## Game testing tools (2026-12-04, later)

For a studio testing its own game as much as for a player: frame times recorded and compared, a bug report from one
key, and Windows builds run through Proton the way Linux and Steam Deck players run them. Valhalla's new Testing
page keeps all three.

- *Frame times, every one.* The compositor's game report (`frames.rs`) now carries every gap between the game
  window's frames over the last three seconds, a running count of them, and the window's process. The shell asks
  once a second, so `huginn_gametest.FrameKeeper` keeps each frame exactly once (the count says which are new) for
  the last minute; another process on that screen starts afresh. Unit tests in `frames.rs` (`cargo test`).
- *The overlay and the game bar.* Both draw the last 2.5 seconds as bars (`FrameGraph.qml`), a hitch in amber, a
  dashed line at 60 a second; the overlay adds the 1% low. The game bar gains Record a Test Run, Capture a Bug and
  Keep the Last 30 Seconds. Whatever the stats setting, the corner says when a run is recording, the screen is being
  kept, or a bug report is being made.
- *Test runs* (Super+Alt+R, again to stop; `huginn_gametest.GameTest`, `huginn_frametimes.py`). Every frame with
  the graphics card's and processor's readings, into Documents › Game Tests as .csv in MangoHud's columns (a line
  about the computer, then a line a frame), written as it goes (`.part` until it's finished, flushed each second).
  It stops when the game's process ends, or after four hours. A banner sums it up with Open in Valhalla.
  - The figures: average fps, the 1% and 0.1% lows (1000 over the 99th and 99.9th percentile frame time, nearest
    rank), the usual frame (median), the longest, hitches (over twice the median and 5 ms longer) and a minute's
    worth, and how many frames were close to the usual one.
  - Not tried in other tools: the columns are MangoHud's, so CapFrameX or FlightlessSomething should read them.
- *Bug reports* (Super+Alt+B; `huginn_bugcapture.py`, run apart from the shell at a low priority). A folder in
  Documents › Bug Reports and a .zip beside it: the game's screen (the compositor's Capture now names each screen,
  so only that one is kept), its frames over the last half minute, the logs it wrote since its process started
  (found from its folder, its program's folder, a Windows game's prefix in AppData, Godot's `app_userdata`, Unity's
  `unity3d`, Proton's `steam-*.log`, Valhalla's own record; the last 2 MB of each), and system.txt: the game (its
  program, how long it had run, Proton and prefix, Steam app), the readings, Huginn OS, kernel, processor, memory,
  graphics card and driver, Vulkan, the screens. Text goes through the problem report's Scrubber.
- *The last 30 seconds* (`huginn_screencast.py --ring`): the desktop's screen sharing (so on more than one screen it
  asks which), at most 1280×720 and 30 a second, into a few 5-second pieces in the runtime folder, which
  splitmuxsink writes over in turn. Off until turned on, never kept past signing out.
  - Encoded with H.264 when the computer has it, the lightest on the game first: the graphics card's own (VA-API's
    vah264enc, then vah264lpenc) and x264, both from GStreamer's bad and ugly plugins, which "Media formats from
    Ubuntu" adds at installation; else VP8, which the image always has. An encoder that's listed but won't start
    (a card without H.264 encoding) gives way to the next, and without sound when sound won't record.
  - A capture joins the newest pieces by time (copying the one still being written) and keeps the last 30 seconds
    as clip.mp4 (H.264 and AAC, for any bug tracker): copied when the pieces are H.264, else made from VP8 with
    FFmpeg's x264 at a low priority on two threads. FFmpeg has x264 on every Huginn OS: Ubuntu's build in the
    image, or the one built at installation ("Build them on this computer"). clip.webm only if that fails.
  - Tried: VP8 pieces from GStreamer's test picture and H.264 pieces made with FFmpeg (the image has neither
    GStreamer H.264 encoder to make them), an encoder that won't start giving way. Not tried: a real screen
    through the portal, or a graphics card's encoder.
- *Windows builds through Proton* (`huginn_protontest.py`). Builds are found in a project (Godot's Windows export
  presets, exported or not; Unreal's staged and packaged builds; .exe files in build folders, not crash reporters,
  installers or helpers). A run uses Valhalla's own launch (umu-run when it's there, else `proton run`), with a
  prefix per build and per Proton, or a fresh one thrown away after; `PROTON_LOG=1` into the run's own folder with
  the game's output. Closed after a minute, it passes if still running; Test in Every Proton does that in each.
  - What went wrong, in plain words with what to do: missing DLLs (Visual C++ runtime, DirectX's extras, .NET,
    Steamworks), crashes, DXVK/VKD3D failures, SteamAPI_Init, Unreal's and Unity's fatal errors, Easy Anti-Cheat and
    BattlEye.
  - The last ten runs of a build keep their logs. Forge's Build menu has Test in Proton, Export and Test in Proton,
    and Test in Every Proton; Valhalla › Testing › Windows Builds runs them and lists every run.
  - Tried with a stand-in Proton script, not a real Proton (none can be fetched here).
- *Valhalla › Testing* (`huginn_gametesting.py`, `GameTesting.qml`): Test Runs (figures, frame times over the
  run, Compare With… another run with the changes coloured), Bug Reports (picture, clip, logs, a note that goes in
  the .zip as note.txt), Windows Builds. Long runs are summed up on a thread and remembered by size and time.
- Shortcuts: Super+Alt+R and Super+Alt+B, in Settings › Keyboard Shortcuts with the others.
- Tested: `game_testing_test.py` (78: the figures, MangoHud's logs, the keeper, recording and its ends, the ring
  with the real pipeline and the clip joined, a bug report's logs and scrubbing, the shell's capture through its
  own process, Proton runs that pass, crash, close, stop and fail, Forge's tasks, Valhalla's page with real files,
  the game bar drawn in the shell's preview); and code rounds 7, 8, 10, 13 and 14, Godot Manager, Game Mode, sound,
  named apps, desk, devices, sign-in, smoke and a real open.

## Steam Deck readiness (2026-12-04, evening)

A build run the way a Steam Deck shows it, and Valve's Deck Verified checklist kept for each build, in Valhalla ›
Testing › Steam Deck and Forge's Build menu (`huginn_deck.py`). From Valve's partner documentation
(partner.steamgames.com/doc/steamhardware/compat), which now covers the Steam Machine too.

- *As a Deck.* The game runs inside gamescope at 1280×800, at one of the Deck's frame rates (LCD: 60, 40, 30; OLED:
  90, 60, 45, 30) with gamescope's nested refresh, `--force-windows-fullscreen`, optionally drawn at 960×600 and
  scaled up with FSR, and with `SteamDeck=1` as Steam sets on a Deck (Valve doesn't document it, but games check it).
  Windows builds go through the same Proton plan as Testing › Windows Builds (their Proton log in the run's folder);
  Linux builds and games run from their engine (Forge: Godot's Run the Game, Unreal's Play with -ResX/-ResY) run
  as they are. It says plainly that it shows the look, not the speed.
- *Real size.* The compositor's screens report now has each screen's size in millimetres (`sizeMM`, from the
  monitor's EDID), so the window can be as big as a Deck's screen on this monitor (7.0" LCD 150.8×94.2 mm, 7.4"
  OLED 159.4×99.6 mm), the game still drawn at 1280×800 and scaled to fit. A screen that reports no size, or an
  unlikely one, gets 1280×800 pixels and is told so.
- *The picture.* A while after it starts, a picture of gamescope's window (found by its process in the window list,
  cut out of the compositor's Capture: `own_grab` takes an area now). `fit_of` finds black bars: fills 16:10,
  16:9 with bars above and below (allowed), or narrower (fails). The page shows it beside 9- and 12-pixel guides drawn
  to the picture's scale, for Valve's text-size rule.
- *The checklist.* Valve's ten criteria in five groups, said plainly with what to do (Steam Input's glyphs,
  ShowFloatingGamepadTextInput / ShowGamepadTextInput, no unsupported-hardware warnings, launchers). Worked out where
  it can be: system support from the last Proton run (or a Linux build), anti-cheat from Proton's findings, the
  resolution from the last picture. Your answers win; clicking one again takes it back. The verdict follows Valve's
  categories: a System support failure is Unsupported, any other Playable, all passing ready for review. Copy the
  Checklist gives Markdown.
- Kept in ~/.local/share/huginn/deck/<build>.json, with each build's last ten runs' folders.
- Tested: `game_testing_test.py` (101: the gamescope command, real size on scaled and turned screens, the fit of
  pictures, the worked-out answers and verdicts, Markdown, runs of a Linux build, an engine command and a Windows
  build through a stand-in gamescope and Proton, Forge's tasks, and the page with real files: answers, the copy, a
  run started there). The compositor's tests. Not tried: real gamescope (the test copy of the image hasn't got it),
  a real Deck, or a monitor's real EDID size.

## Shipping to Steam and itch.io (2026-12-04, night)

Forge's Ship sheet and Build tasks upload a game's builds: to itch.io through butler, to Steam through SteamPipe
(steamcmd). `huginn_ship.py` does the work (and is the command the tasks run), `huginn_shipping.py` is the sheet's
side, `ShipSheet.qml` the sheet.

- *Set up once, for the team.* `.huginn-ship.json` in the project: itch.io's project (user/game) and a channel for
  each build folder; Steam's app ID, a branch, and a depot for each folder; what to leave out. The Steam account
  that uploads is each person's (`~/.config/huginn/ship.json`, per app), as are where the tools are.
- *The tools.* Neither is in the image. Get butler: itch.io's broth server (no checksum is published; the zip is
  refused if a name would land outside its folder, and kept only if it runs). Get steamcmd: Valve's tarball (the
  same checks; it updates itself the first time it runs). Also found: either on the PATH (Ubuntu's steamcmd
  package), a Steamworks SDK's ContentBuilder, the itch app's own butler.
- *Signing in is yours.* Sign In types `butler login` or `steamcmd +login NAME +quit` into Forge's terminal; you
  finish it there (the browser for itch.io; password and Steam Guard for Steam). Signed in is read from butler's
  credentials file and from steamcmd's config.vdf listing the account. Nothing here holds a password.
- *A release.* Its version (read from Godot's config/version, Unreal's ProjectVersion, package.json or Cargo.toml,
  or typed), its patch notes (the commits since the last release that went up, else the last tag), and a Git tag
  if asked. Each folder is looked over first: there, not empty, a program for its system (an .exe; an executable
  ELF), steam_appid.txt flagged for Steam, debug files and .git left out; a folder that isn't ready stops it all
  before anything goes up.
  - itch.io: `butler push FOLDER user/game:CHANNEL --userversion V --if-changed --ignore …` (`--dry-run` to check).
  - Steam: an app build script written to the cache with its depots inline, each depot's folder its own
    ContentRoot, Desc "V: the first note", SetLive for the branch (never the default branch, which Valve only sets
    live on Steamworks' site: said so), Preview to check; run as `steamcmd +login NAME +run_app_build … +quit`.
  - Results: itch.io's new build number and Steam's BuildID, and plain words with what to do for a refused
    sign-in, Steam Guard, a wrong app ID or depot, butler not signed in, a project that isn't the account's.
  - Each release is kept with its commit in `~/.local/share/huginn/ship/`; the sheet lists them.
- *Forge.* Ship to itch.io, Ship to Steam, Ship Everywhere and Check What Would Ship in the Build panel once it's
  set up; Ship to Steam or itch.io… (Shipping… after) in any game project with an engine to build with.
- Tested: `ship_test.py` (46): versions, suggestions, looking builds over, the app build script, patch notes
  since a release, stand-in butler and steamcmd (pushes, dry runs, BuildIDs, Steam Guard and sign-in refusals,
  the default branch, a missing folder stopping everything, the tag), the downloads from a server here (and a zip
  that would escape its folder refused), the Build tasks, the sheet's side, and Forge's window running Ship to
  itch.io through its Build panel and signing in through its terminal. Not tried: the real butler or steamcmd, or
  itch.io's and Steam's servers (none can be reached from here); butler's exact words for a new build number are
  matched loosely.

## Game testing tools only for game makers (2026-12-04, late)

The test runs, bug capture, the last 30 seconds and Valhalla's Testing page are studio tools; shown to every player
they'd be clutter and confusion. Settings › Desktop › Game testing tools (`gameTesting`: auto, on, off) decides.

- *Automatic* (the default, `huginn_frametimes.testing_on`): on for someone who makes games here: Godot from Godot
  Manager, Godot's project list (made the first time Godot is opened), Unreal found by Forge, a Godot, Unreal or
  shipping project among Forge's recent ones, or anything the tools have made (runs, bug reports, Proton or Deck
  runs). Not a Godot that's merely installed. Off for everyone else.
- What it hides: the game bar's testing row and its hint (the frame-time graph stays: it's for everyone), and
  Valhalla's Testing button (a banner's Open in Valhalla still opens the page). The keys still work in Automatic,
  and using them turns it on; with Off they say the tools are off and where to turn them on.
- Checked on the way: gamescope is in the image (Ubuntu puts it in /usr/games, which the session's PATH has), and
  the options Huginn gives it all exist in its 3.16.20. It can't run here without a real graphics card.
- Tested: `game_testing_test.py` (105).

## The keyboard and the screen reader (2026-12-04, night)

Every control in Huginn's own apps and in the shell is now something Orca can name and press, and something Tab
reaches, with a ring round it, and Space or Return works.

- Shared controls: `Pressable` (apps and shell) is a focusable button named by its `name`, else the first words
  inside it, else its icon (`x` → Close, `back` → Back and so on). `Toggle` is a check box named by the words
  beside it, `SetChoice` options are radio buttons, `Seg` says whether it's chosen, `TextBox` is named by its
  placeholder. `SetRow` names the switch or choice on it (also one inside a Row) after its title, and a row that
  opens a page is a button.
- Words where there were none: Tempo's transport and track buttons, Camera's shutter, Recorder's button,
  Shortcuts' colours, Settings' pointer sizes, the per-app notification switches.
- The dock: each app says its name, what it is (for Forge and the like) and whether it's open; Menu or Shift+F10
  opens its menu. Stacks and the Apps button too.
- The control centre was all bare mouse areas: its header buttons, Wi-Fi and Bluetooth switches (and their
  Settings links), quick tiles, sliders (with a value Orca reads and arrow keys), app volumes, devices, media
  keys, background apps, looks, menu style and the history buttons now all speak.
- Still to do: Photos, Documents, Lens and Archives draw their own grids with bare mouse areas.
- Tested: `a11y_test.py` (55): 21 apps, every Settings page, the desktop, start menu, control centre, game bar
  and layouts walked as Orca walks them, none unnamed; Tab, the ring and Space on a switch.

## Forge, round fifteen: the studio's tests, several terminals, symbols across the project (2026-12-05)

- Tests panel (`apps/huginn_code_tests.py`, new): every kind the project has, at once, each test tagged with its kind.
  - GUT: tests from `.gutconfig.json`'s dirs (or res://test, res://tests), inner `Test…` classes too; run as
    `godot --headless -d -s --path … addons/gut/gut_cmdln.gd -gexit -gjunit_xml_file=…` (`--no-window` on Godot 3);
    one test: `-gdir= -gtest=<script> -gunit_test_name= [-ginner_class=]`.
  - gdUnit4: suites anywhere outside addons; `GdUnitCmdTool.gd --ignoreHeadlessMode -rd <tmp> -a <folder or suite>`,
    one test by leaving its suite's others out with `-i Suite:test` (the suite is its class_name, else the file's).
  - dotnet test: projects that reference a test SDK (not Godot's own .csproj); `--list-tests`, then a TRX report;
    one test by `--filter FullyQualifiedName=…` (Name= for a bare name, ~ before arguments).
  - CTest: the newest build folder with CTestTestfile.cmake; `--show-only=json-v1` gives each test's add_test line and
    label; `--output-junit`; what a failing test printed shows with it. Before a build it says to build first.
  - Run All goes kind by kind; Stop stops the queue and puts what was running back to not run; a run that dies
    before its report (Godot crashing) fails its tests with the last lines it printed.
- Several terminals: tabs at the top of the panel (named from the shell's title, else Terminal 1, 2…), + and
  Ctrl+Shift+`, Ctrl+PgUp/PgDn, × or `exit` closes one, closing the last hides the panel. Run uses the one in front.
  (The first one is made while the panel's binding asks, and told about after, which was a binding loop.)
- Go to Symbol in the Project (Ctrl+T, # in the palette): an index made in a background thread (files listed there
  too, so new ones count), kept per file until it changes, at most 8000 files of up to 2 MB; open files count as
  typed. Ranked name, starts-with, contains, then letters in order; add-ons, ThirdParty, vendor after the project's own.
- Symbol shapes for GDScript (func, class, class_name, signal, enum), C# (types, methods, properties), Godot shaders,
  GLSL, HLSL and Lua: Go to Symbol, the outline and the breadcrumbs had nothing for them without Godot's editor open.
- C#: csharp-ls first (OmniSharp after); Languages › C# fetches it with `dotnet tool install --tool-path` into
  Forge's tools folder, no password.
- VS Code's command names map to the new commands (showAllSymbols, terminal.new/kill/focusNext/focusPrevious).
- Tested: `code_round15_test.py` (54): stand-ins for Godot (GUT's and gdUnit4's command lines and reports) and dotnet
  (list, TRX, tool install); CTest and pytest are the real ones; the window: the panel, Ctrl+T, real terminals.
- Not yet: debugging C# (netcoredbg isn't in Ubuntu's archive).

## Forge, segment one of the studio features: the running game, live changes, bug reports (2026-12-05)

The game Forge runs now talks to Forge the way it talks to Godot's own editor. Godot 4.7.2's source
(core/debugger, servers/debugger, scene/debugger, core/io/marshalls.cpp) was the reference; everything was tested
against the real Godot 4.7.2, headless, in the test sandbox (official build, checksum checked; not in the image).

- `apps/huginn_godot_link.py` (new): Godot's Variant encoding both ways (all types decoded; what Forge sends
  encoded), framing (32-bit length, then Array [message, thread, data]; the main thread is 1), and GameLink, a
  QTcpServer on 127.0.0.1 (port chosen by the system) that the game reaches with `--remote-debug tcp://127.0.0.1:PORT`.
  On connect it turns off the game's breakpoints and error breaks (Forge's debugger is the DAP one through Godot's
  editor) and turns on "profiler:servers" [true, [32, false]].
  - Frames: "servers:profile_frame" (frame, process, physics and script times in seconds, then the slowest
    functions by signature id), "servers:function_signature" ("res://x.gd::LINE::Class.func", the line being the one
    after `func`). The frame time is the work only, so the frame rate is frames counted per second as they arrive.
  - A stutter: past the budget and at least twice the median of the last 120 frames, after 30 frames.
  - "error" (OutputError: time, file, func, line, error, description, warning, the call stack). push_error's own
    place is Godot's C++, so the panel uses the first stack frame in the project.
  - "reload_scripts" [paths] (state kept), "scene:reload_cached_files" [PackedStringArray], "scene:request_scene_tree"
    → "scene:scene_tree" (6 values a node; a node's type is its script's class_name, else the script's path),
    "scene:set_object_property" [id, name, value]; "debug_enter" is answered with "continue".
- `apps/huginn_code_game.py` (new): GameSide (Backend.game) and BugReports (Backend.bugs).
  - Forge's runs of a Godot 4 game get the argument (Builder takes a `decorate` hook; Run too); not the editor,
    exports, imports, checks or scripts, and not when the project runs over SSH or in a container.
  - Running Game panel (the gauge): live frame rate, a 240-frame graph with the budget line, Stutters (each with
    the functions that took the time; click → its `func` line), Slowest (since start), Errors (with the stack);
    Watch for stutters, Send saved changes, Aim for 30–144 fps. A status bar pill while it runs.
  - Saves: .gd → reload_scripts; .gdshader, .tres, .tscn and other resources → reload_cached_files; .cs → says it
    needs a run again (once).
  - Tweak: the number under the cursor in GDScript or a shader, while the game runs, gets a handle (drag; Shift ×10;
    ◂ ▸). The text changes, the file is saved (the game reloads it); a top-level `var x := <number>` is also set on
    every live node of that script (found in the scene tree by class_name or path), since a reload keeps state.
- Bug reports: huginn_bugcapture records the game's project by name in report.json (not its path) and tells the
  game bar where it is; the notification gets Open in Forge; Valhalla's bug detail too (the project found among
  Forge's recent ones by name). Forge's Bug Reports (the bug in the rail; this game's first) and the report view:
  the clip (QtMultimedia in BugClip.qml, loaded on demand so Forge opens without it), where the logs point in the
  code (Godot's at:/backtrace, res:// paths, .NET's `in …:line N`, file:line and Unreal's file(line), matched by
  the end of the path inside the project), the logs, the computer, a note, Copy for the Issue Tracker (Markdown).
  A second start of Forge hands the report to the one that's open (Code.listen's message has a third line).
- Tested: `code_round16_test.py` (66), against the real Godot 4.7.2: the codec and messages, stutters traced to a
  function and its line, the slowest, errors with stacks, a saved script reloaded ("before" → "after" printed by the
  game), a member variable set live (speed 450.5 printed), a shader reloaded, watching off, sends off; bug reports
  read, noted and copied; the ways in; the window: panel, pill, the number handle (Larger → saved → in the game).
- Not covered: Unreal (Unreal Insights traces aren't read; Live Coding is Windows-only); C# hot reload.

## Forge, segment two of the studio features: shader preview, scenes in words, scene-aware rename (2026-12-05)

Tested against the real Godot 4.7.2 (headless, test sandbox only) and Qt's real shader baker (qsb 6.10.2, now in the
image: `qt6-shader-baker` in 48-huginn-code.list).

- `apps/huginn_shader_preview.py` (new): Godot's shading language → GLSL 450 for a Qt ShaderEffect, baked with qsb
  (`--glsl "330,300 es,150"`, plus SPIR-V for Vulkan).
  - The user's text is kept line for line after `#line 1`, so qsb's `ERROR: :N:` lines are the user's lines.
    Declarations are blanked, the other stage's functions too; fragment()/vertex()/sky() become `_godot_<fn>` and a
    generated main() calls them. Uniforms go in the std140 block as `u_<name>` (a #define keeps the user's names);
    Forge feeds huginn_time, huginn_item, huginn_sprite, huginn_texture_pixel_size and huginn_turn.
  - canvas_item: drawn on a sprite over a GridMesh (vertex() runs; VERTEX in pixels, UV, COLOR, TEXTURE, TIME,
    SCREEN_UV, FRAGCOORD). spatial: a lit sphere ray-traced in the fragment stage (ALBEDO, ROUGHNESS, METALLIC,
    EMISSION, NORMAL_MAP, ALPHA; unshaded honoured; vertex() not shown). sky: EYEDIR from a slowly turning camera.
    particles and fog: said plainly they have no preview.
  - Controls from hints (hint_range, source_color, hint_enum, bool, vecN, the texture hints and repeat/filter);
    arrays and mats are fixed. "Make it the first value" rewrites the uniform's declaration in place.
  - ShaderPreview (Backend.shader) compiles on a worker thread (newest version wins), puts errors in Problems
    (source "shader preview"), keeps the last good component as stale. ShaderTextures ("image://shadertex/…") draws
    the stand-in pictures (white, black, clear, normal, flow, noise, screen, a crystal sprite).
- `apps/huginn_godot_scene.py` (new): .tscn/.tres read and written back exactly (sections keep their raw lines and
  the blank lines between them; only changed sections are rewritten; load_steps kept right where it exists).
  - diff(old, new): rows in words (property changes with values shown short, nodes/resources/connections added and
    gone, renames and moves followed by unique_id, else by path).
  - merge3(base, ours, theirs, choices): by node identity (unique_id, else path; path aliases follow renames, so
    parent/from/to/editable refer to the right nodes); a node new on their side goes at the end of its parent's
    subtree; a real clash (both changed one value differently; removed on one side and changed on the other)
    is a conflict with ours/theirs/base; resource id clashes are renamed.
  - scene_refs(root, script_res, name): connections' method/signal and property lines in scenes whose node uses the
    script (directly or as an instanced scene's root); path_edits for moves; sidecars (.uid, .import); broken().
- `apps/huginn_code_game.py`: SceneSide (Backend.scenes): isScene, changes(rel, staged), commitChanges(sha),
  conflict(rel), settle(rel, choices), broken (looked for 1.5 s after a save, on a worker), refs/rename_in_scenes,
  relocated(src, dst).
- `huginn_code.py`: references and rename include scenes for GDScript; Files' Rename… and the new Move To…
  (`moveTo`, `moveTargets`) share `_relocate` (sidecars move, open documents follow, res:// paths rewritten).
- `Code.qml`: the preview pane (Ctrl+Shift+V; Knob sliders, colours, choices, pictures; errors → their line), the
  diff sheet's In words / As text, the Settle the scene sheet, Move To…, broken paths under Problems (and in the
  status bar and the rail's dot). The sheet now hides for any empty value (`!!win.sheet`).
- Fixes found by the tests: the preview's ShaderEffect is built from the state itself (its `mine` binding could
  lag the state's change signal, so the effect was never made); Move To… can put things at the project's top;
  Move To… lists empty folders and not the file's own.
- Tested: `code_round17_test.py` (63). Translated shaders baked by qsb; the translated GLSL drawn by Mesa's
  llvmpipe through EGL (surfaceless, ctypes; `gl_VertexIndex` defined as gl_VertexID for GL) and its pixels checked
  (tint × glow, a uniform changed, vertex() moving the sprite, the sampled picture, the lit sphere, the sky's
  up and down); scenes written by Godot round-tripped exactly; the diff in words; a three-way merge loaded back by
  Godot with both sides' changes, ours or theirs for the clash; references and renames of a function, a signal and
  an exported variable (an instance's too) with Godot still connecting them; a script renamed and a folder and a
  file moved with Godot loading the scene; broken paths; a real `git merge` conflict settled; the window's pane,
  sheets and Problems section. Rounds 5–16, a11y and the smoke test still pass.
- Not covered: visual shaders (.tres VisualShader), shader includes (#include), a 3D shader's vertex() and its light().

## Forge, segment three of the studio features: a Steam Deck, frame budgets, crash reports (2026-12-05)

Tested against the real Godot 4.7.2 (test sandbox only), a stand-in Deck (OpenSSH's sshd run as the test user on
127.0.0.1, which Forge can't tell from a Deck but for SteamOS and a screen session), and a real C program's real core
file read by the real gdb. Not tried on a real Steam Deck: that's the first thing to check on one.

- `apps/huginn_remote_deck.py` (new): Decks in ~/.config/huginn/decks.json; Forge's own key ~/.ssh/huginn_deck
  (ed25519, comment "Huginn Forge"), put on the Deck by ssh-copy-id typed into Forge's terminal (the password is typed
  there by the person; Forge never sees it), or "own" for a Deck already reached with the person's SSH settings.
  - ssh: BatchMode, StrictHostKeyChecking=accept-new, one shared connection (ControlMaster/ControlPersist=120 under
    ~/.cache/huginn/deck-ssh), ssh's errors said as what to do (plain_why).
  - probe: os-release, board_name (Jupiter = LCD, Galileo = OLED), home, arch, free space, and the screen session:
    the environment (DISPLAY, WAYLAND_DISPLAY, XAUTHORITY, XDG_RUNTIME_DIR, DBUS…) of the person's plasmashell/kwin
    (Desktop Mode) read from /proc/PID/environ, or gamescope (Game Mode: refused, with how to switch).
  - Sending: the project's files (not .git, .godot/editor, .godot/shader_cache, folders with a .gdignore, or the
    export presets' folders) compared by size and mtime with `find -printf` there; what's changed goes as one tar
    stream over ssh (Python's tarfile, mtimes kept), what's gone is removed there. Godot itself (the same binary,
    by content hash) under ~/huginn-forge/godot/<hash>/.
  - Running: `cd DIR && exec env … SteamDeck=1 sh -c WRAPPER huginn-forge GODOT --path . --fullscreen …` over its own
    ssh. The wrapper runs the game with fd 3 = ssh's stdin (a background job's stdin is /dev/null in sh) and a
    watcher that kills the game when that closes, so Stop, a killed Forge or a lost connection all stop it. Forge's
    game link: the `--remote-debug tcp://127.0.0.1:PORT` Forge's decorate() adds is carried back with
    `ssh -R 127.0.0.1:RPORT:127.0.0.1:PORT` (RPORT asked of the Deck, ExitOnForwardFailure). The exit code is the
    game's (128 + signal from a crash).
  - Builds: `--folder DIR -- ./exe` (Godot's Linux exports, Unreal's Packaged/Linux), `--proton` for a Windows .exe
    through the Deck's newest Proton (STEAM_COMPAT_DATA_PATH in ~/huginn-forge/<project>/proton-prefix).
  - ~/.cache/huginn/deck-runs/<project>.json while a run goes: GameSide.saved() sends the saved file (push()) before
    it tells the game to reload; the Running Game panel says "on <Deck>".
- `apps/huginn_code_deck.py` (new): Backend.decks: the sheet's list (checked when opened), pair() (port 22 checked,
  key made, ssh-copy-id in the terminal, tried every 2.5 s for 4 minutes), make default, forget.
- `huginn_build.py`: deck_tasks(): Run on the Steam Deck (<name>) for a Godot project (not C#, not Flathub's Godot),
  for Linux builds (linux_builds()) and Windows builds; "setup:deck" opens the sheet (askDeck). Builder.output(),
  task_group(), was_stopped().
- `apps/huginn_budgets.py` (new): budgets.toml ([[budget]] scene, fps, slack, seconds, warmup, stutters, memory_mb,
  draw_calls, nodes, where, args); each run with `--resolution 1280x800 --disable-vsync --max-fps 0` (SteamDeck=1),
  the game link without Qt (a socket; set_skip_breakpoints, profiler:servers), frame time = the profile frame's
  frame time (the main loop's whole frame), after the warmup. Monitors ("performance:profile_frame", once a second)
  by the indices this Godot gives ClassDB.class_get_integer_constant("Performance", …) (cached by binary). Judged by
  the (100 − slack) percentile, stutters (over budget and twice the median of the last 120), caps; the slow frames'
  functions (self time) at their `func` line. On the paired Deck when it's ready (where = auto), else here; a
  windowless Godot needs no screen there. JUnit + JSON; exit 1 when one fails.
  - Forge: test kind "budgets" (test_frameworks, _find_tests, _test_runs → budget_results()); the Tests panel shows a
    budget's numbers, a graph of its frames against the budget (Canvas) and the slow functions as links; command
    "Frame Budget: Add One for This Scene" (Code.addBudget).
- `apps/huginn_crash.py` (new): read(text) for Godot's crash handler (signal, the error before it, the C++ and
  GDScript backtraces), .NET exceptions, Unreal's [Callstack], gdb backtraces, AddressSanitizer/UBSan, Rust panics,
  Python tracebacks, Wine/Proton backtraces; match() puts each frame in the project (res://, inside the project, or
  another computer's path that ends the same way, unique only); headline(). core_stack(): gdb -batch "bt 60" on a
  core file or `coredumpctl dump PID`. capture(): a "<game> crash <date>" folder in Documents › Bug Reports
  (report.json kind "crash", crash.txt, logs/, .zip), scrubbed like a bug report. capture_journal(): a journal entry
  of systemd-coredump (MESSAGE_ID fc2e22bc…, only my own UID), its project (Godot --path, inside a recent Forge
  project, an exported game's .pck by name), Godot's own log (user://logs/godot.log) when fresh.
  - Forge: a run task that ends non-zero with a crash in its output (a Deck run too), or a game whose link drops with
    a fresh crash in its godot.log (a run from the terminal): Code.crashCheck() → a report → `crashed` → the window
    opens the file at the line, the crash card in Bug Reports (the game's frames, Engine and System Too, Report…).
    The same crash seen twice within 30 s is one report. Bug Reports and Valhalla's Testing list crash reports.
  - The shell (huginn_gametest.py): `journalctl -f -o json MESSAGE_ID=…` while the game testing tools are on; a crash
    of mine → `huginn_crash.py capture --journal` (nice) → a banner: "<game> crashed", Open in Forge.
  - The image gets systemd-coredump (48-huginn-code.list); gdb was there already.
- Tested: `code_round18_test.py` (65). Crashes: Godot's real crash (OS.crash, signal 4 then abort) read and matched;
  a real segfault's real core read by gdb (hit, game.c line 6); samples of the others; a report; a journal entry with
  a stand-in coredumpctl handing over the real core. Budgets: real scenes measured headless (a light one passes; a
  25 ms one fails naming burn() at its func line; a spiky one's stutters and node cap), JUnit and the exit code; one
  that crashes while measured; one measured on the stand-in Deck. Deck: pairing (the key let in, ssh-copy-id typed),
  probe, what's sent, the first run and the next (only what changed, what's gone removed), a crash there, Stop
  stopping it there, refusals (Game Mode, no session, C#, Flathub), a build folder; Forge: the Build tasks, a run on
  the Deck reaching Forge's game link, a save sent there and taken by the running game, Stop, a crash there opening
  enemy.gd line 6, budgets in the Tests panel (one on the Deck); the window: the Deck sheet, the crash card, the
  budgets' graphs. Rounds 5–17, a11y, game testing and the smoke test still pass.
- Not covered: Game Mode runs (Steam would have to start the game: Valve's devkit tools do that, and Forge doesn't
  use them); pairing through Valve's devkit service (its request isn't documented); breakpoints in a game on the
  Deck (the Running Game panel works there, Godot's debugger stays local); Unreal frame budgets (Unreal Insights);
  a crash's core when the system keeps none (core dumps off).

## Forge: the studio setup (2026-12-05)

The mockup direction chosen was "A · Checklist" (canvas "Forge: studio setup"): the start page as five steps, the
current one open in place.

- `apps/huginn_code_studio.py` (new): StudioSetup (Backend.studio). What's here is looked for on a worker: Godot
  (huginn_build.godot_command; its version from Godot Manager's record, else `godot --version`), Unreal (unreal_root
  and Engine/Build/Build.version), `git config --global user.name/email`, git-lfs. Steps: engine, git, project,
  deck (huginn_remote_deck.find), budget (budgets.toml; the main scene from run/main_scene, a uid:// found in the
  scenes' headers, cached by project.godot's mtime). Shown while not skipped or closed (Forge's state "studio"), with
  no project or a game project open (Godot or Unreal); not for other folders.
  - Git: saveGit() → `git config --global`, and `git lfs install --skip-repo` when LFS is here.
  - Clone: `git clone --progress` with GIT_TERMINAL_PROMPT=0 and ssh in BatchMode, progress read from git's own
    lines; a failure that's a sign-in (AUTH) offers Clone in the Terminal (the same command typed in Forge's
    terminal); a folder that's there already offers Open It. Opened in Forge, and a Godot project with no .godot
    yet gets Build › Import Assets run, so it runs straight away.
  - New Godot project: project.godot (config_version 5, this Godot's features, 1280×800), main.tscn + main.gd,
    .gitignore, .gitattributes (eol=lf; LFS for art, sound and models when git-lfs is here), `git init -b main`.
  - Frame budget: huginn_budgets.add(main scene, 60 fps).
- Code: Backend.studio; askStudio (Build › Studio Setup…, "setup:studio" in deck_tasks for game projects) and a
  command; the start page's checklist (studioView) over the usual start page, or over open files when asked for
  (win.studioOpen); all done: TRY IT (Run the Game, Run on <Deck>, Run the Tests) and Close, and Open <main scene>.
- Tested: `code_round19_test.py` (38): detection with the real Godot and a stand-in Unreal folder, Git saved in
  git's own settings, a real clone (file://) opened and imported by the real Godot, a failing clone and one wanting a
  sign-in, a budget added and found by the Tests panel, a Deck paired, close/skip/reopen kept, a non-game folder,
  a new project loaded by Godot (its name, 1280×800, its main scene); the window: the checklist, a step open in
  place (project, Git), all done, Skip.

## A day on the PC: the daily-driver audit (2026-12-05)

A walk through a normal day on a gaming desktop (three screens, a Radeon RX 9070 XT, Steam and Proton, Discord,
browsing and sync, sleep, Bluetooth audio, printing, Windows still on the computer), fixing what could be fixed
without the hardware.

- **Drives inside the computer in Files** (`apps/huginn_drives.py`, new; Files and the session use it). Files only
  listed drives plugged in, so Windows' drive and a second SSD (a Steam library) couldn't be opened at all. lsblk
  now reads PARTTYPE/PARTLABEL/UUID/MOUNTPOINTS; the EFI, Microsoft reserved and Windows recovery partitions, BIOS
  boot, swap, small NTFS/FAT ones (OEM recovery), loops and Huginn OS's own (also its encrypted disk) are left out.
  They show after the places (Backend.internalDrives), locked ones with a lock. Opening one may ask an
  administrator (udisks' filesystem-mount-system); `/etc/polkit-1/rules.d/50-huginn-drives.rules` lets a sudo-group
  person at this computer, in the session in front, open and unlock without a password (an encrypted drive still
  needs its own key). Opened ones are remembered (files.json keepDrives, by UUID) and huginn-sessiond opens them a
  second after sign-in, in the background, never prompting; × closes one and forgets it.
  - BitLocker (lsblk "BitLocker"): unlocked through udisks with its password or the 48-digit recovery key, on
    udisks' input; the sheet says which.
  - Windows' drive when Windows didn't shut down (Fast Startup, hibernation): ntfs3 refuses it, so it's opened
    read-only with a line saying how to make it writable. A refused password isn't retried.
  - The places island goes to icons (names in their tips) when the drives make it wider than the window, then the
    drives too (FontMetrics, no binding loop).
  - A clash found on the way: Files already had `_inside` (search inside folders); the drive list is `_internal`.
- **The clock beside Windows.** Windows keeps the computer's clock in local time and Linux in UTC, so each moved the
  other's time by the zone's offset. The Installer now says when Windows stays (`windowsStays`: it looks at every
  disk) and the engine writes /etc/adjtime LOCAL then (Engine.clock(); also for shrink and the Windows import).
  Settings › Date & Time has "Keep the clock as Windows does" (`timedatectl set-local-rtc`), shown when Windows is
  found (an NTFS/BitLocker partition or Microsoft's reserved one) or it's already on.
- **Windows on another disk** was left out of the boot menu: "erase" turned os-prober off and hid the menu whatever
  else was on the computer. Now only when Windows doesn't stay.
- **Packages** (Install-Recommends is off, so recommends never came): `steam-devices` (Steam Controller, Deck as a
  controller, Index, and hidraw for PlayStation and Switch Pro pads in Steam Input), `gnome-keyring` and
  `libpam-gnome-keyring` (a Secret Service: Mail, the browser's sync key, git-credential-libsecret; the sign-in
  screen's PAM already had pam_gnome_keyring, optional). Microcode was already there (linux-image-generic depends on
  both), and VA-API for AMD is in mesa-libgallium now.
- Tested: `daily_driver_test.py` (56): which drives show (a PC with Windows, a games SSD, a BitLocker drive, a USB
  stick, a snap; Huginn OS's own encrypted disk; an older lsblk), opening one and its prompts, Fast Startup's
  read-only fallback, a refused password, kept drives at sign-in (a locked one waits), Files opening, remembering,
  BitLocker's wrong password and recovery key, closing and locking again; the Installer's clock for five plans and
  the boot menu with Windows elsewhere; Settings' switch; the package lists; the window narrow and wide. The
  installer, boot, a11y, Game Mode and update tests and the smoke test still pass.
- Left for the PC (can't be checked without it): the 9070 XT on Mesa 26 (RDNA 4 needs this kernel's firmware),
  three screens through sleep and wake, Bluetooth headphones after waking, Discord's screen sharing on the Wayland
  session (through xdg-desktop-portal-wlr), a real printer, and the keyring at sign-in (with sign-in by itself it
  asks for the password once).
- Not changed: Electron apps (Discord, VS Code) don't know the Huginn desktop, so they keep their sign-ins with
  Electron's basic storage rather than the keyring. Making them use it means XDG_CURRENT_DESKTOP=Huginn:GNOME, which
  changes more than that (xdg-open, xdg-screensaver, Qt and GTK guesses); left for a decision.

## Forge: the bug hunt's findings (2026-12-05)

A read-only bug hunt of Forge at 075f660 (by another agent, "Muse") found 104 things: 2 critical, 21 high, 47 medium,
24 low, 10 polish. Each was checked against the code as it is now (studio setup had moved lines) and fixed where it
was real. `code_round20_test.py` (87) has a check per finding, named by its number.

- **Critical.** CR-1: Run's command for the file in front put its name inside double quotes, so a file called
  `x"; touch …; echo ".py` ran the middle; and C, C++ and Rust built to the shared /tmp/huginn-run. Now the name is
  shlex-quoted and what's built goes in ~/.cache/huginn/forge-run (0700). CR-2: the AI's guard against reading files
  of secrets looked at the path as the model wrote it, before it was cleaned up; `a\.env`, `.env ` or a link to .env
  got through. Now `secret()` checks the cleaned path and the real file it reaches, for READ, the open file and edits.
- **Unsaved work and Git.** Commit with nothing staged used to stage everything (secrets and build output included):
  it now commits nothing and the window asks (naming the files) before Commit All (`commitAll`). reload() keeps
  unsaved text in local history first and tells the language server; Discard and Perforce Revert refuse a tab with
  unsaved changes and keep what the file held; a branch switch stops when a tab couldn't be saved; Replace All is
  worked out first (a bad group changes nothing), asked about with its count, done as one undo step in open tabs and
  saved with a check (not forced) in closed ones, counting only what changed. Doc.save's fallback for a folder that
  takes no new files keeps the old text first and never truncates before writing. New files are made with O_EXCL;
  .code-workspace, .huginn-run, .huginn-debug are written atomically. Run, Debug, builds and tests stop when a file
  couldn't be saved. A scene settle checks its save.
- **Commands a project brings** (H-2, H-3; like VS Code's workspace trust, per command): .huginn-run, .vscode tasks
  and launch entries, .huginn-tasks.json and extensions' commands are shown whole (tasks as the file writes them, so
  ${file} doesn't ask again) and allowed before they first run, again when they change (Code.askTrust / trustAnswer,
  state "allowed", hashes). One set in Forge is allowed already. Dev containers already showed theirs. VS Code's
  "weak" quoting is quoted strongly; `cd` into the project is shlex-quoted.
- **Robustness.** Language helpers: malformed messages passed over, a 64 MB cap, every open question answered when a
  helper stops, 30 s timeouts, restarted up to three times (not when stopped on purpose). Claiming a file (Perforce,
  LFS) only asks on the worker; its state changes on the window's thread. Git's status after a change on disk is
  asked on a worker (blame, history and save-time claims are still on the window's thread: left). The game link:
  packed arrays checked before anything is made for them, scene-tree requests forgotten when the game changes, a
  failed write drops the link, malformed frames counted. Deck: probes that hang no longer wedge pairing, transfers
  that stop moving end after 60 s, a run file only counts for the process that wrote it, Proton picked by version,
  the key made private again, only known-hosts ssh options from decks.json, links out of the project not sent.
- **Shader preview.** Every sampler kind declared (and arrays with their size, not "True"), with a note on its line
  when the preview can't feed it; an #include noted; the preview's own lines numbered from 100000 and 200000, so its
  errors never land on yours; only the preview's u_ taken off names in messages; a forward declaration no longer
  blanks the next function.
- **Scenes in Git.** Comments in sections are kept (`Section.loose`), a ; or # comment's quotes no longer swallow the
  sections after it, two parts with one key are both kept, a node renamed or moved without a unique id is followed
  (with its children), the [gd_scene] header merges (theirs-only uid changes come in), and renames find connections
  to nodes inside instanced scenes.
- **Crashes and reports.** Cores dumped into a private mkdtemp folder, gdb without argument values; the Scrubber
  (Huginn's bug reports too) hides passwords, tokens, bearer and URL passwords, known token shapes and private keys,
  field by field, failing closed; the last Godot crash in a log is read, its script frames never taken as native; a
  library's own file that exists isn't claimed for the project; a bad TRX duration no longer loses every result.
- **The window.** The editor's own keys give way to remapped shortcuts (edFree); Ctrl+PgUp/PgDn between terminals
  from anywhere; the Files list's menu from the Menu key or Shift+F10 (Pressable.menuAsked) and File: Rename… / Move
  To… / Move to Trash / Show in Files in the command list; a live number nudged with Ctrl+Shift+Up/Down (Alt for
  ten); the clip track a real slider (arrows, Home, End, Space); a clip that can't play says why over its picture;
  the find bar has × and fits a narrow pane; popups stay on screen; only the active pane lights its line; Escape
  closes the bug view and the Ship sheet; a clash sheet isn't dismissed by a stray click; "are you sure" (win.sure)
  before deleting a branch, forgetting a Deck, breaking someone's lock, resetting shortcuts or removing an
  extension; AI answers render as Markdown once they're in; the notebook bar fits a narrow pane.
- **Help.** Forge, not Code; Ctrl+Shift+T, blame, Tab and Ctrl+Shift+V described as they are; the new questions and
  keys described. Toasts: a failed VS Code import reads as one, the shader preview's engine text kept out of it.
- **Not a bug:** L-9 (Godot writes a Callable as its header alone). **Left:** H-12's remaining synchronous calls,
  M-39's status bar and terminal tab overflow, L-11, L-12, L-14, L-20, parts of L-17/L-18 (.NET bare types, Python
  SyntaxError frames, localised dotnet lists), and most polish items (P-1, P-2, P-4 … P-9).
- Tests changed with it: rounds 7, 8, 9, 14 and 18 allow the project's commands as a person would; round 8 expects
  strong quoting; round 14 commits with commitAll; round 16 finds the nudge buttons by their new names; round 17 cuts
  the user's part at the new markers; the stand-in Perforce reconciles against the revision you have. Rounds 5–20,
  the glass UI, the fuzzer, a11y, daily driver and the smoke test pass.

## Electron apps and the keyring (2026-12-05)

Chromium (and every Electron app: Discord, VS Code, Slack) chooses where to keep secrets from XDG_CURRENT_DESKTOP
and only uses the Secret Service on desktops it knows; on "Huginn" it fell back to a hardcoded key. The session now
says `Huginn:GNOME` (huginn-desktop-session, and DesktopNames in huginn.desktop): Chromium goes down the list,
xdg-utils match the whole value (still generic), Huginn's portal config and autostart go by "Huginn" first, Qt's
theme is set explicitly. Sign-ins saved before keep working (OSCrypt still reads v10 data). An upstream patch (try
libsecret on desktops Chromium doesn't know) is drafted in out/chromium/ for the user to send; once it's in most
apps, `:GNOME` can go.

## Tempo, Clips, Easel and Flipbook: the bug hunts' findings (2026-12-05)

Four read-only bug hunts at 075f660 (Tempo 84 findings, Clips 120, Easel 107, Flipbook 63) and a headless GUI run over
all four. Each finding was checked against the code as it is now and fixed where it was real; each app has a new test
with a check per finding, named by its number: `tempo_round6_test.py` (64), `clips_round7_test.py` (55),
`easel_round14_test.py` (46), `animate_round2_test.py` (31).

- **Shared.** `GlassWindow.typingText` (a text field has the keyboard): every app's single-key shortcuts give way to
  it. Meter is a real slider (arrows, PgUp/PgDn, Home/End, Accessible Slider with a name and value; clicks land
  where the thumb is drawn); SetSlider passes its name on; a Seg with words shows its tip after a moment's hover or
  with the keyboard's focus; Glyph has box and oval.
- **Tempo.** Playback threads carry a generation, so a stopped player can't come back; Stop never raises. A song
  opened is tidied first (words for numbers, notes past the end, regions longer than 2000 s); its own song list and
  state.json tolerate bad data. MIDI: SysEx, system common, CC and bend are parsed (`parse_midi_bytes`), the sustain
  pedal holds notes. Inserting or deleting a section moves tempo/signature changes and the cycle with it. WAVs are
  written atomically and read with checks; frozen and comped audio cached and bounded (`AUDIO_BUDGET`). LV2: a
  plugin that can't run is marked and skipped, controls clamped (NaN dropped), events bounded, the URID map locked,
  the catalogue cache validated. The sound editor: pencil per channel, labels follow edits, undo carries the recipe
  step, Save on a format it can't write makes a WAV copy. The window: notes, steps, automation points and tempo
  changes take the keyboard and have names; drags are held and committed on release; leaving the editor with changes
  always asks.
- **Clips.** Transcription got its prompt (CR-1); a project with words where numbers go opens (tidy_project), a
  damaged one is kept as .corrupt and said (CR-2). SRT milliseconds carry. Saves go through a part file; a broken
  sync chain says so. Exports guard their part files and fall back to stereo when the IAMF mix fails; a program that
  can't start says so everywhere (`_on_start_failure`). Locked tracks are respected by every edit. Waveforms and
  proxies keyed by mtime_ns; relink drops the proxy. Ducking, multicam sync (with "unsure" said), onset detection
  chunked, tracking capped at 300 s. Start Over asks. The timeline follows the playhead; clips and library tiles take
  the keyboard; missing media is dark red on the timeline as the help says; knobs, wheels, pan and faders are sliders.
- **Easel.** Files: .easel version and damage checks, a PNG's size read before it's decoded, ORA/PSD layers bounds-
  checked and what was skipped said; sRGB converted on open and written on export with the dpi; canvases capped at
  64 MP. A failed save or close keeps a recovery copy (`easel-recovery`), offered on the start screen. Dirty tracking
  by state id; drags on opacity, adjustments, smart filters and styles are one undo step. Curves copy on write;
  normalize keeps all layers; groups can't contain themselves (`break_cycles`). Batch can be stopped. The window:
  Escape and Ctrl+W, a discard sheet before New/Open replaces unsaved work, sheets above the canvas, the menu flows
  on a narrow window.
- **Flipbook.** A file with words where numbers go opens and draws (CR-1); what loading leaves out (a second camera)
  is said. Save returns whether it worked; New/Open/close never drop unsaved work silently (a recovery copy is kept
  and said, CR-2); Save In Another Folder (Ctrl+Shift+S) writes first, never over another file. Exports: PNG checks,
  in-memory formats capped at 2 GB, sprite sheets at 16384 px, videos through a part file with ffmpeg killed and
  cleaned up on failure, Stop, a second export said, export names that check sidecars. Moving a run onto a keyframe
  says what was replaced; a run can't move past 100000 frames; the camera's wheel is one undo step and a locked
  camera doesn't switch layers. A hidden or faded folder's sounds follow it. Lip sync with a folder-first mouth, an
  empty mouth, pasted symbols inside themselves, no-op edits, and Space stuck after focus leaves: all handled. Tool
  letters, F5–F8 and file keys give way to typing; the timeline scrolls and follows the playhead. Flipbook is in
  ci-smoke now; animate_pro_test skips its bucket checks without OpenCV.
- **Help.** tempo.md, easel.md and animate.md describe the keys, menus and sheets as they are.
- **What the reports got wrong.** Tempo's five edit-test failures (GUI run, numpy 1.26) don't reproduce here (101/0
  on the shipping numpy 2.3); the store now copies chunks anyway. Clips H-11: audio_sync's sign is consistent; it
  now also says when it isn't sure. Clips M-43: the dark red card was the picture, not the timeline; the timeline
  now matches the help. Easel: ORA hidden groups already hide their insides.
- **Left at first, done since (the same day; tests `tempo_round7_test.py`, `clips_round8_test.py`,
  `easel_round15_test.py`, `animate_round3_test.py`).**
  - Tempo: H-8, honestly: plugins still run inside Tempo, but it leaves a mark while open (`open.json`, the song's
    plugins) and a faulthandler record (`crash.log`); next time it says it closed suddenly and, when the crash was in
    `huginn_tempo_lv2`, which plugins were in the song (`last_time()`); the help says so. The mediums: the sink and mic
    formats checked, cycle seams trimmed, notes timed from the clock, MIDI keyboards found as they're plugged in (and
    stuck notes let go), caches keyed by an edit counter, region cuts that rebase controllers and comps, quantize kept
    inside its region, the drum grid's half-step tolerance, mastering on a worker, game loudness for mono. L-4: a game
    export past 500 files says how many it left (plan and message). L-5: a song's sounds are read only from inside its
    folder, or by full path if they're sound files (`resolve`); unsaved sounds go to a private cache folder, not /tmp.
    L-8: any selection change but a box lets the spectral box go. L-9: previewing a spectral effect needs a box too.
    L-11: Measure the Selection is in the Check pane. P-1: Hear Myself (Smart Controls of a microphone track): its own
    small output, opt-in, says to use headphones. P-2: empty game variations are skipped. P-3: Alt+arrows move 10 ms.
    P-4: labels at least 9 px; the spectrogram's frequencies on dark chips.
  - Clips: set() changes only a clip's own settings, as the kind of value they are (`SETTABLE`), and a drag is one undo
    step and one save; transitions use the renderer's frame-and-a-half, refuse reversed or ramped neighbours, and go
    (said) when their clips stop meeting; keyframes a frame apart at 60 fps; trimming a start keeps keys on their
    footage; fades drawn never longer than the clip (`fades`), ending on the last frame shown; ducking follows solo;
    overlapping captions start where the last ends (left-out ones counted); missing footage matched by size (`size` on
    each media item), never guessed between two; ids checked on load (`ID_OK`); saveFrame at the film's size with its
    name taken at once; scopes drawn in the background; the player survives a bad frame; matching colour through
    `_bg` with an atomic LUT; a free-space check before export (`export_bytes`); exactly the film's frames exported;
    multicam refuses sped or reversed cameras; flattening keeps keyframes; Follow says why not; markers named and
    coloured (double-click); keying for compound clips (colour picked from the picture); a blend list; snapping (N,
    reach at most half a second); Fit (Shift+Z); a draggable playhead; scrollbars; the words keyboard (Left, Right,
    Shift, Delete) with the playing word worked out 4 times a second; the film's name kept as typed; debounced edits
    keep their clip; the speed stretch follows the playhead; track buttons say on or off; Escape closes the mixer and
    stops playing; a project saved through a unique temp file; folder scans that skip what can't be read.
  - Easel: Tab stays in an open sheet; text Done gives the canvas the keyboard; Save and Export ask before replacing a
    file; a fill reaches a soft selection's edge and takes no step for nothing; moves land on whole pixels and a tiny
    drag puts back what it moved; Free Transform takes the mask along; Quick Selection's reach capped at 600 px and
    compared in whole numbers; Liquify kept as bytes and let go with the tool; clone offsets on whole pixels (patch by
    patch); history doesn't wait for the newest step; ragged selections outlined on a coarser grid without OpenCV and
    each selection outlined once; layer rows' eye, fold, mask, lock and arrows are named buttons, always there, and
    layers drag up and down the list (`dropLayer`); colour chips and the swap take the keyboard.
  - Flipbook: undo within 64 MB; symbol pictures pruned to 400; a changed sound file's outline read again; sounds
    kept by their place from the animation's folder (and re-pointed by Save In Another Folder), an export says which
    it left out; waveform and lip sync read at most what they use (20 minutes for lip sync, said); the sheet's .tres
    path quoted; animated SVG written frame by frame through a part file; the bucket's mask fine enough for its gap,
    its seed the nearest open point; text sized (24–200) and re-worded (Edit Words, or double-click); nested symbols
    left one level at a time; folders however deep; an empty layer and a zero zoom don't crash; a name a file can't
    have is said; what a newer Flipbook put in a file is kept, and unknown drawings are said; the pen's double-click
    drops its doubled point.
  - Still left: Easel's colour picker, Curves pad and gradient markers by keyboard (M-17's rest); Clips' L-16 (audio
    transitions unverified), L-21 (meters), L-22 (HDR and multichannel conformed), L-29 (frame ticks), P-13/P-14;
    Tempo's MIDI channels (all merged, as most keyboards send on one).
- Tests: every Tempo, Clips, Easel and Flipbook suite, the fuzzers (apps_fuzz on Tempo, Easel and Flipbook; Clips'
  own), Code rounds 5–20, the glass UI, a11y, daily driver, lint and the smoke test (58 of 58) pass.

## The compositor: the bug hunt's findings (2026-12-05)

A read-only hunt of `compositor/` at 075f660 (four audits: protocol crashes, focus and input, DRM and outputs, RDP and
the bus) found 73 things: 9 critical, 12 high, 24 medium, 22 low, 6 polish. Each was checked against the code and
fixed where it was real. It builds with no warnings; clippy has 30 style notes and no correctness lints; the unit
tests (now 9) pass; a nested run with the shell is clean, and a run as installed refuses the bus calls below from
anything but Huginn's own programs.

- **Panics a client or a screen could cause** (each one ended the whole session). A minimised or other-space window
  asking to maximise, go full screen or resize; an X client asking to resize with no button held; an X window gone
  before XWayland's answers arrived (~15 sites now log); a layer surface with every screen gone (closed instead; it
  goes to the main screen before "the first"); a resize grab ending any way but a release (the shared
  `finish_resize` now runs from the grab's unset, so a lock cutting one short no longer leaves the window "resizing");
  a screen plugged in with no modes yet (its EDID late or broken: set up when they arrive, as `DrmScanEvent::Changed`
  now sets a screen up again); a lost GPU context (the session ends cleanly instead); coming back to the computer when
  the card won't activate as it was (tried with the screens reset); no renderer for a frame, a new screen or a
  disconnect (logged, tried again); cursor and drag icons of clients gone, a cursor theme with no pictures, the main
  loop's dispatch and flush, an SSD header narrower than its buttons, poisoned locks on the render path.
- **The bus.** `org.huginn.Compositor`'s typing, clicking, pasting, Screen Sharing, screen and window pictures, screen
  changes and sign-out answer only Huginn's own programs: one of Huginn's binaries, or Python running a script from
  /usr/share/huginn-apps, -shell or -os with nothing slipped in (`-c`, `-m`, LD_PRELOAD, PYTHONPATH…). The rest get
  AccessDenied (or the empty answer their callers already handle), logged with the caller's process. It is a lock on
  an open door, not a wall against a program running as the person and set on getting in. HUGINN_DEV=1 lets anyone.
  The empty `Screenshot` method is gone.
- **Screen Sharing.** The server itself insists on 12 letters and digits and a port of 1024 or above (only the app
  did); each failed connection makes the next wait longer (2, 4… 30 s) and after ten it takes no more, which the app
  shows ("someone tried and failed ten times… share again for a new password"); pointer moves from a viewer are
  coalesced; clipboard work runs on at most four threads. The certificate now names the computer (a SAN), lasts two
  years (was ten), is made again a month before it ends, and its fingerprint is shown beside the address to read out.
- **Input and windows.** Shortcut inhibition follows the window with the keyboard, not the one under the pointer, and
  never holds back locking the screen, the text consoles or the hardware keys. A virtual keyboard's keymap is the
  seat's only while it types: the next key from a real keyboard puts the seat's own back. Alt+Tab moves only the
  choice and brings the chosen window forward when Alt is let go (each window passed used to come forward). A lock
  ends Alt+Tab (and tells the shell), a divider drag and half-done gestures; a divider drag ends when either window
  goes. Super+drag un-maximises first and leaves full-screen windows alone; a drag whose window dies ends; a finger
  drag snaps and unsnaps as the pointer does. A program minimising itself no longer moves the keyboard elsewhere; a
  dead menu's focus is noticed. The keyboard's model (XKBMODEL) is used. The remote input method is claimed only for
  typing, not pointer moves. GameMode no longer takes a title ending in .exe for a game, and retries after a bus
  error.
- **Screens.** A screen that fails to be set up is taken away and tried again (three times) instead of being left
  for the desktop to lay out on with nothing drawn; a new screen gets night light and colour filters; colour-matrix
  and HDR blobs are freed when replaced, and HDR's metadata is set before the colour space (rolled back if it won't
  take); same-model screens without serials are told apart (`@connector`, the old key read once); a gone screen's
  timers and frame stats go too; a driver that keeps refusing tearing flips is only asked now and then (the vendored
  Smithay patch).
- **Limits.** At most 16 frames wait per screen and 64 for windows; window pictures at most 8192 px a side (the copy
  `try_reserve`d); a client buffer's numbers checked before the one unsafe copy; screen pictures in the runtime folder
  kept to the newest 32 and two minutes; X windows' sizes clamped; gtk-shell's menu addresses checked like the
  appmenu's (a sound unique name and paths, else none); colour luminances checked as the protocol requires.
- **What the report got wrong.** C-19: posting `unsupported_feature` on the manager for an ICC creator is what the
  protocol says to do when ICC isn't advertised. D-6: IronRDP serves one connection at a time (it accepts the next
  only when one ends), so "one person at a time" holds.
- **Left at first, done since (the same day).** Screen Sharing: a share can be view only ("Let them use my mouse and
  keyboard" off: the viewer's input is dropped); the clipboard is shared only when "Share the clipboard both ways" is
  on (off by default); the password is for the first viewer in, once: when they leave, the share ends ("A password is
  for one person, once. Share again for a new one"), and failures count only until someone is in (`Guard`, kept
  across a share restarting). D-9: IronRDP's audio queue still can't be seen, so sound is held back instead: a probe
  goes through the server's queue and, while it hasn't come back for a second, sound waits rather than piling up
  (`Sent::Queued/NoWay/Gone`). The bus: `ShareStartWith(output, port, user, password, cert, key, control, clipboard)`;
  status carries `why`, `control` and `clipboard`. C-7: start-up failures end with a message, not a panic (`or_quit!`).
  C-11/C-12: HDR, zoom and blur reuse their copy textures per GL context (`Copies`, at most four sizes), restore the
  texture they borrowed, free garbage only in its own context, and blur captures over 2 MP at the light levels. C-17:
  the dev winit second screen draws its windows. C-18: Xwayland's state survives its disconnect for callbacks still on
  their way (`xwm_gone`). C-20: a raise with no X window manager is skipped. C-21: the sign-in screen goes once every
  window has drawn on its screen (or after 3 s), not when the first screen draws. B-L2: a gesture ages out after 2 s
  and on its device being unplugged. B-P1: the dead bottom-edge snap is gone. A-C6: `xwm_state` answers after
  XWayland goes. Unit tests 10; clippy has no new notes.
- The prebuilt compositor in `prebuilt/` is rebuilt for these sources.

## Sign-in: the deep dive's findings (2026-12-05)

A read-only, security-first dive into the sign-in service, the PAM bridge, the greeter and the lock screens (33
findings: 4 high, 12 medium, 12 low, 5 polish; no critical, no way in without the password). Each was checked against
the code and fixed where it was real. New test: `signin_round2_test.py`; `greeter_test.py` and `locker_test.py` follow
the changes; the real-PAM check (`signin_real_check.py`, root, a throwaway system) is unchanged.

- **Expired passwords (H-1).** PAM's "the password must be changed" (12) was told as "isn't allowed to sign in now" and
  nothing could change it. Now the sign-in screen and the lock screen ask for a new one, twice, and change it:
  `huginn_pam.change()`, `Session.authenticate(old, new)`, the service's `signin` takes `new` and answers `expired`,
  the greeter and the locker have `renew` and `renewPassword`. The account's own rules decide what may be a password
  (their message is shown). `huginn-lock` and `huginn-signin` include common-password; the autologin stack doesn't.
- **PAM's conversation (M-2, L-2…L-4, M-5).** Only the first hidden prompt gets the password; a prompt that shows what
  is typed, or a second hidden one, gets a conversation error. Changing, each prompt gets what its words ask for.
  Passwords are bytearrays, copied straight into PAM's memory and wiped after; a NUL, text that isn't text or a name
  with control characters is refused (and counted). An unknown name and a wrong password read the same; a module's
  own words only for the rest. A failed `PAM_TTY` is noted; a failed copy is PAM_BUF_ERR.
- **Throttling (H-2, M-1, L-1, L-9).** The Qt compositor's unlock now waits after wrong passwords like the others;
  the lock screen's waits come from `huginn_pam.Misses` (no quiet fallback to none); a flood of made-up names evicts
  only the oldest that aren't waiting; a worker dying while checking counts as a try. **M-4, not done:** pam_faillock
  can't be put in our stacks around `@include common-auth` correctly; that is the system's common-auth (pam-auth-update)
  to choose. The files say so.
- **The lock screens (H-3, M-3, M-10).** logind's "unlock" (which any program in the session may send) is refused while
  the lock screen works; after it has failed three times in one lock it's honoured, so a broken lock screen can't shut
  anyone out. The lock screen and the Qt compositor check passwords in a short-lived helper (`check_isolated`, the same
  file) with a 25 s limit: a crashing or hung module is a no. The Qt compositor unlocks only after a right password.
- **The service (M-7, M-10, L-3, L-7, L-8, L-10).** A message that can't be handled drops its connection, never the
  service; starting properly removes the fallback's flag; a check that hangs is stopped after 30 s (a no); the screen's
  power buttons do nothing while a password is checked or a desktop is starting; `--people` leaves out who signs in by
  themselves unless root asks; `state.json` is 0600 and its folder 0700. The daemon and its workers can't be dumped
  (PR_SET_DUMPABLE), which a session started from them doesn't inherit.
- **The screen (H-4, M-9, M-11, L-11, L-12).** The round buttons, the other people, the session choice and the go
  button take Tab and Space or Return and say what they are; what the service says is a status the screen reader is
  told. Caps Lock is shown beside the password (from what the letters typed come out as). A person's own text size and
  contrast (Settings › Accessibility) apply before they sign in. Restart and Shut Down ask for a second press. The
  service stopping mid-try is said. Weather's description says its place shows before sign-in when allowed.
- **Smaller things.** The live session's autologin writer and the initramfs script check the name as every other
  writer does (and the uid), and write atomically; the fallback unit is sandboxed; `signin.conf.d` gets its mode set.
  PAM files say why pam_permit is safe where it is.
- **Not done, and why.** M-6: the sign-in service's unit can't be sandboxed: every desktop it starts is its child and
  would inherit the limits (a read-only /usr, no network, a capability bound that breaks sudo), as the report itself
  says of NoNewPrivileges. M-8: switching to a text console while locked stays, as in GNOME and KDE: it isn't a way in
  (each console asks for its own sign-in) and it's the way back when something's wrong. M-12: who's listed and the own
  wallpaper stay the defaults (Settings › Sign-In Screen changes them). P-4: Lock.qml is the preview session's only.

## Writer, Sheets, Slides and Documents: the office deep dive's findings (2026-12-05)

A static and runtime dive into the three office apps, the layer they share and the PDF Reader (119 findings: 3
critical, 30 high, 47 medium, 30 low, 9 polish). Each was checked against the code and fixed where it was real. The
runtime part found no app bugs (its failures were a test machine without `gi` and `cryptography`). New test:
`office_round1_test.py` (90 checks); `sheets_grid_test`, `sheets_formula_ui`, `slides_motion_test`, `fuzz_round3_test`
pass unchanged.

- **Saving never loses work (D-H1, W-H6, P-C1, D-M7, D-L4).** `save()` says whether it worked. A document that couldn't
  be saved is never replaced by the next one opened or made; closing keeps the window once and says so (closing again
  closes it). A failed save is tried again in 15 s and the status reads "Not saved", not "Saving…" for ever.
- **`write_atomic` (D-H3, S-L8, P-L1, W-L7).** A temporary file of its own (two windows on one file no longer share
  one), flushed to disk before it takes the name, the folder after; the original's permissions kept; through a link to
  the file it points at. Removed if the save fails.
- **Another program's changes (D-H4).** The office apps note the file as they read it; if something else writes it
  meanwhile, what's here is saved beside it as "… (my changes)" and theirs is left alone.
- **Opening only what each app keeps (W-C1, D-H7, P-H6, D-H5).** Writer reads a text file's encoding (BOM, UTF-8, else
  Windows-1252); one that isn't UTF-8 opens as a UTF-8 copy, so the original's bytes are never written over. Files over
  64 MB, or with a NUL, aren't opened as text. Writer, Sheets and Slides open their own kinds and the foreign ones they
  convert, nothing else (a binary dropped on Writer, a `config.json` dropped on Slides, used to be saved over). PDF
  Reader's drop asks about unsaved changes like its sidebar does.
- **Copies of foreign files (D-M4, D-M5, P-P2, D-L1).** Written at once (it existed only in memory until the autosave),
  into Documents when the original's folder can't be written. The recent list gets the copy, after it's open, under the
  right app (Sheets and Slides were recorded as Writer). LibreOffice's converted file in /tmp is taken away.
- **Files from other suites (W-H1, W-H2, W-H3, W-M1, W-M2, S-M6, P-H1, P-H2, P-M1, P-L2).** A new `huginn_ooxml`
  opens every .docx/.xlsx/.pptx: limits on entries, on the whole archive expanded and what's actually read, and on how
  far one part may expand; password-protected files said; a DOCTYPE or entity anywhere, in UTF-8 or UTF-16, refused;
  every damaged part a plain "couldn't open" (ParseError, BadZipFile, RecursionError and bad numbers used to crash).
  A pictures read once however often it's used; a picture's size read from its header before it's decoded. In a
  PowerPoint file a damaged slide refuses the file (it used to open with the slide missing); damaged layouts, masters
  or notes are in the notice. The reader closes the file.
- **The notice says what didn't come across (W-H4, W-H5, W-H7, W-M5, W-M7, S-H4, S-H5, S-L1, S-L7, P-H3, P-H4, P-H5,
  P-M2, P-M4, P-M10).** Word: hidden text (now left out, as Word hides it), pictures it can't show (BMP, TIFF, WebP now
  come in as PNG), linked pictures, fields, bookmarks, links within the document, headings below level 3, first-page
  and even-page headers, pictures in headers. Excel: array formulas, named ranges, links to other workbooks, links on
  cells, 3-D references and range unions, sheets listed but missing; column widths now reach the last column.
  PowerPoint: videos and sounds, several masters (each slide now keeps its own master's shapes: frames were keyed by
  layout name only), slide sizes other than 16:9 and 4:3, links in text, cropping, slide timings.
- **Excel's last results (S-M10, S-H5).** For a formula Sheets can't work out (an unknown function, a named range,
  another workbook, a 3-D reference) the value Excel saved is shown while the formula is as it came, kept in the .hsheet
  and written back to Excel files.
- **Sheets undo (S-C1, S-H7, S-M12, S-L12).** Steps are a cell, a sheet or the whole workbook: inserting or deleting rows
  and columns, a cut from another sheet, and adding, renaming, moving, duplicating or deleting sheets are undone on every
  sheet. Deleting a sheet is undoable and said. Typing keeps one cell, not a copy of the sheet. A cut follows its sheet
  when sheets move.
- **Sort (S-C2, S-M7).** A sorted formula's references to cells of the block follow those cells; everything else (a rate
  on another sheet, a range, a fixed row) stays. Whether the first row is a header is judged from the data (words over
  numbers, or bold over plain), not from whether its first cell starts with a digit.
- **Text that's text (S-H6).** Strings from Excel, inline or shared, that look like numbers, dates, TRUE or formulas stay
  text (an inline "=SUM(…)" came in as a live formula).
- **The engine (S-H2, S-H3, S-H8, S-H9, S-M1, S-M2, S-M5, S-M8, S-M9, S-L2…S-L4, S-L9, S-L11).** ISERROR/ISERR/ISNA see
  errors worked out inside them. A chain of thousands of cells is worked out from its far end instead of showing
  #CYCLE!. Sheet names in references are matched without regard to case when rows move and sheets are renamed. Text is
  held to Excel's 32,767 characters (REPT, CONCAT, TEXTJOIN, &). A decimal comma is read where it's the custom; "5.",
  "(1,234)" and an en dash read as numbers. YEARFRAC has its five bases (30/360 by default). ROW() and COLUMN() alone
  say where they are. A0 and rows past the grid are #REF!. 1 Jan – 28 Feb 1900 have Excel's numbers. Too big a number
  is #NUM!. CHAR(0), negative counts and MID from 0 are errors; a last empty argument is allowed. TODAY() and NOW()
  move on with the clock.
- **CSV (D-H2, S-L5, S-L6).** A CSV-backed workbook that gets a second sheet is saved as a .hsheet beside it (the CSV
  stays as it was); Duplicate isn't offered on a CSV. Pasted text keeps its spaces; tab-separated text from Excel keeps
  quoted tabs and line breaks in their cell; pipes are recognised.
- **Writer (W-M10…W-M14, W-L1, W-L6, W-L8, W-L9, W-L11, W-P1, P-M7).** Capitals are shown, not typed in (and go back to
  Word as caps). Page Setup margins are an undo step of their own, and Writer's page follows when they're undone. Esc
  on a new footnote takes it away. A picture that can't go into a Word file is said after the export, and an SVG is
  converted rather than labelled PNG. Links go to the web, mail or a phone only (file: and javascript: links aren't
  made or opened). Replace respects Match Case; "1 replacement". An undated comment has no 1970 date. A PDF that
  wasn't written isn't reported as exported. Unlinking keeps a colour chosen for the words. Phone photos come in the
  right way up (Slides too).
- **Slides (P-H7, P-M3, P-M5, P-M6, P-M8, P-M11, P-L3, P-L5, P-L6, P-P1).** A deck from a file is checked item by item
  (ids, kinds, numbers, the look) and pasted items the same way. Undo keeps pictures shared between steps (only replaced
  ones count) with a 400 MB budget; a run of typing is one step for at most four seconds. Exports catch every error.
  New decks are written atomically. Build durations come from the file; a second effect on one thing is counted. A
  presenter jump stops a transition under way. Shrink-to-fit finds its size by halving. The exported title is the
  deck's. The picture cache drops what's unused for two months, or past 512 MB.
- **The lists and the Reader (D-M1, D-M3, D-M6, D-L2, D-L3, D-L5, D-L6, D-H6, D-M9, D-P1, D-P2).** A file gone mid-list
  or a deleted launch file no longer breaks the list; the lists follow the folder; two files of one name say their
  kind; how many more past 200 is known. The shared recent list is written whole. The Reader's in-place save (a folder
  it can't write) never leaves a half-written file, and refuses a file with a NUL anywhere; its scan stops at 500 across
  both folders. Its dialog takes Esc and Enter. Dates from another year say the year; a folder that can't be shown says so.
- **Checked and left (with why).** S-H1: `=-2^2` is 4 in Excel too (negation binds first). P-M9: a hidden slide can be
  reached by typing its number, as in PowerPoint. P-L4: PowerPoint repeats a field's id on every slide itself. W-P2: the
  "+ (pages >= 0 ? "" : "")" makes those bindings follow the page count (now commented). W-L10/S-P1: Ctrl+S, Ctrl+O and
  Ctrl+N are the app menu's.
- **Not done yet.** Spilling (S-M4): range results still show their first value. Locale-formatted display of numbers,
  TEXT()'s full format codes (S-M3), whole-row type checks beyond headers, and the filter list past 500 values (S-L10).
  Word round-trip depth: list restarts (W-M9), table borders (W-M8), footnote formatting and comment replies (W-M6),
  checklists and quotes as Word styles (W-L4, W-L5), live contents pages (W-L3). Writer's per-keystroke whole-document
  work (W-M4) and Replace All as one step (W-L2, needs a runtime check). Rename and trash in the document lists (D-M2),
  backups and crash recovery (D-M8). Grid, Slides and Writer screen-reader names (S-M11, P-M12, W-M15) are a pass of
  their own.

## The everyday apps: the deep dive's findings (2026-12-05)

A static and runtime dive into 44 everyday apps and the framework they share (237 findings: 2 critical, 33 high, 85
medium, 95 low, 22 polish). The runtime part (ci-smoke 48/48, the suites) found no app bugs beyond what's below. Each
High was checked against the code and fixed where it was real; the Mediums and Lows that were cheap and clear too.
New test: `everyday_round1_test.py` (45 checks); `phone_test` follows the link change.

- **The vault (H2, M2, M3, L1–L4, M1, M4).** Two apps changing one login at once: merged field by field (the newer
  change wins a clash, and a password that loses becomes the previous one); the Authenticator's drawer merged code by
  code (a code added in one app while another saved used to vanish). A header missing parts, a short token or odd
  key settings (2^30 rounds, not scrypt) are a plain "damaged", never a crash or a stall. One shortest master
  password (10). A changed-away password is forgotten after 90 days. Saved through a temporary file of its own, the
  folder flushed after. Wrong guesses are counted for every app together (a file in the runtime folder), so
  restarting or switching apps doesn't reset the wait. A session agent that died no longer keeps the vault open: the
  app's own idle lock applies again.
- **Passwords (H1, L5, M7, P2, M2).** Words passphrases come from the system's English dictionary (hunspell, about
  70 bits in five words), or ten from the built-in list where there's none (four of 141 were 29 bits, rated
  Strong); the meter rates a phrase by its words. Export asks for the master password. A CSV comes in whole or not
  at all, saved once. The window gets a password only while it's shown or edited. A damaged vault offers its spare
  copy (Use the Spare Copy), keeping the damaged one beside it.
- **Authenticator (M5, L7, L9, L10, M6).** Google's exports with MD5 or seven digits come in as they are; a key
  shorter than 16 letters is refused; one odd entry no longer empties the list; the screen-scan picture is always
  removed. `--shot` of Passwords or Authenticator is always the demo (it could render live codes).
- **Mail (MAIL-1…4, 6–8).** Proton Mail Bridge works: its ports start TLS after hello, and on this computer its own
  certificate is trusted (from its settings folder). The new-mail notice says who, not the subject. Drafts and the
  cards and invitations handed to other apps are 0600. A message over 64 MB isn't pulled into memory; attachments
  are measured without being decoded. Deleting or moving while locked is refused (it came back at the next check).
  A saved program or installer comes with a warning. The Google scope is described as it is.
- **Messages (MSG-1, 2, 3, 4).** Only https homeservers (or http to this computer): the password and token never
  travel in the clear. The chat and settings say devices aren't verified yet. Received files past 512 MB aren't
  downloaded (they're held in memory to decrypt). An account without its own store key gets one, never "huginn".
- **Phone (PHONE-1, 3, 4, 6, 7, 2).** A pairing request without a time gets the older protocol's code (from the two
  keys): there is always a code to compare. A file must say its size, within 8 GB and the room there is, at 64 KB/s
  or better. The pairing prompt and window say what pairing grants (mouse and keyboard, clipboard, texts). A link
  from the phone is offered with Open, not opened by itself. Long names keep their kind. Sending files from hidden
  folders in your home or system folders is refused. **PHONE-2, the bus:** any program you run can already read
  the texts' store and your files directly, so a caller check on the session bus wouldn't be a boundary (and KDE
  Connect's own API is the same); left as is.
- **System (H1, H3, H4, H5, M5, M7, M8, L1, L2, M4, M6, M2, M10).** The polkit rule for installing Ubuntu's
  packages without a password stays (asked for earlier); the App Store now says so instead of "asks for your
  password". The live session's rule only applies while the computer started from the live medium (casper on the
  command line), whether or not the installer took it away. The installer no longer rewrites boot pointers on
  removable disks; the engine checks a manual plan itself (real, distinct, unmounted partitions), the account
  password (6 or more, the system's rule), the start-up options, language and time zone, and keeps control
  characters and commas out of the account's full name. The polkit agent answers polkit only; a package name is
  checked on the apt path too. Restore points you make are capped at ten (oldest go), and undoing to one is put back
  if /boot fails. A backup's "unchanged" is to the hundredth of a second where the drive keeps that, and only your
  own backups are listed. **M1 (huginn_pk) checked:** 0 isn't PackageKit's success (1 is), so a transaction that
  never finished already fails.
- **Files, Archives, Photos (F-1, A-1, A-2, P-1, P-2, P-3, P-5, P-9, P-10).** The trash lists every drive's (a second
  disk, a separate /home: things trashed there were gone from view). Unpacking checks the files and size against
  the room there is and a limit, refuses entries built to expand, and says a password-protected or oddly packed zip
  instead of crashing with a half-made folder. Photos' Rotate is an edit (original kept, EXIF kept, written whole);
  an original is tied to the file it was taken from, so a picture put there since is never overwritten by an old
  edit or revert; pictures over 120 megapixels aren't edited; trashing a picture takes its kept original and edit
  with it; edits only on pictures in the library; "Saved as a copy" is news, not a failure.
- **Settings, Disks, Machines, Sharing (SE-1, DK-1, MA-1, MA-2, SH-1).** The hotspot password is three groups of four
  (about 60 bits). Erase looks at the drive again just before it acts and refuses if it isn't the one chosen.
  Deleting a machine, going back to a snapshot and deleting one take a second press. Viewer says the first
  connection trusts what answers (FreeRDP keeps it and refuses a different one later).
- **Money, Calendar, Notes, Reminders, Terminal (M1, M2, CAL-1, CAL-2, CAL-3, N-1, N-2, R-1, R-2, T1).** A new
  `huginn_store` (read_json, write_json) writes whole and flushed and never reads a damaged file as an empty one: it
  moves it aside and the app says so (Money, Calendar, Reminders). Money's import adds two equal transactions on one
  day as two. Calendar shows a failed save. A note that can't be saved isn't thrown away by opening another or
  trashing it. Deleting events and reminders takes a second press. Terminal pastes inside bracketed-paste markers
  when the program asks for them; otherwise several lines wait for "Paste Them". **T2 checked:** `-e` running its
  command is what every terminal does; it's how the system terminal is used.
- **Smaller ones.** Calculator reads the local decimal mark and adds percentages as calculators do (50 + 10% is 55).
  Screenshots in one second get their own names. Fonts says a removal that failed. The welcome tour is marked seen
  once it has shown. Shortcuts runs a command only if it was put in through Shortcuts (fingerprints kept apart from
  shortcuts.json; those already there when updating stay yours). Clipboard history doesn't keep text shaped like a
  key or token and checks the text it stores is the text whose types it checked; its claim says what it does.
  Crash reports always scrub (a fallback when the full scrubber can't run) and hide password=/token:/Bearer values.
  The shared `write_whole` uses a temporary file of its own and flushes the folder. Demo data uses astrid.
- **Not done, and why.** C1, signing the OS update channel: on hold, as decided before. Backup encryption (H2) and
  making backups read-only (M3) are features of their own. F-01: `--demo` for Notes, Photos, Documents, the office
  apps and Terminal (they have no demo data; the tests set their own home). SH-1's fingerprint check on first contact
  needs a confirmation flow. MSG-2's emoji verification, MSG-5/6/7 (deleting, read state on the phone, MMS),
  PHONE-5's preview setting. Clipboard images and pinned items' age. The Tier-2 apps' remaining Mediums and Lows (Books,
  Clock's missed alarms, Contacts' second address, .ics truncation notice, and the accessibility pass, X-1) and Tier
  2B's (Feeds, Maps, Music, Podcasts, Video, Weather), which are low-risk and next on the list.
- **Left at first, done since (the same day).** *Backups:* each backup writes down every file's SHA-256 and mode
  (`.huginn-sums.json`); copied files are read-only; "Check This Backup" reads it all back and names what changed or
  went; restore puts the modes back. Backup says plainly when the drive isn't encrypted. *Disks* can erase to an
  encrypted drive (LUKS2 through UDisks, the password never on a command line). *Viewer* (SH-1): the first
  connection shows the computer's fingerprint to compare with the one Screen Sharing shows ("They Match: Connect");
  later connections are held to it (`/cert:fingerprint`), not to trust on first sight. *Demo isolation* (F-01):
  Notes, Photos, Documents, Writer, Sheets and Slides use a folder of their own in /tmp with sample files.
  *Messages:* your devices and other people's can be verified or blocked (with the count of unverified ones on the
  Devices button), and your own messages deleted (a second press). *Phone:* a switch to show the phone's
  notifications here without what they say (PHONE-5); a picture or file sent by MMS is said in the text, not an
  empty bubble (MSG-7); texts keep the phone's read state (MSG-6). *Clipboard:* unpinned things go after 30 days.
- **System state.** Privacy: the history files are 0600; "Forget the History" deletes "right now" too and notes when,
  so a stretch the watcher held open counts only from then (PR-1, PR-2); one damaged line no longer stops pruning
  for good (PR-3). Settings: turning the firewall on uses `ufw --force enable` (it waited on a question nobody could
  answer, SE-2); pairing says the device reconnects by itself and how to stop that (SE-3; trusting is what GNOME
  does); power and window-rule files are written whole (SE-4); a Wi-Fi name starting with "-" and anything but an
  address for bluetoothctl are refused (SE-6). Sharing: stopping always asks the compositor, even if the window
  never heard the share start (SH-4), and says when a VPN widens who can ask to connect (SH-3; SH-2 was done in the
  compositor round). Machines: commas in an ISO's or a shared folder's path are doubled for QEMU (MA-3, they added
  options), a disc changed while running is quoted, memory and processors are kept within the computer's own,
  machine.json is written whole, damaged ones are said rather than vanishing, and the run folder is private
  without a runtime folder (MA-4). Devices: polling, idle and low-battery values are only ones the mouse takes
  (DV-1). Game lighting (DV-2): the games' config files carry a token of this computer's, and messages without it
  are refused; requests from web pages (an Origin, or a Host other than this computer) are refused; files written
  before get the token when Devices opens. Tested in `leftovers_round1_test.py` (37 checks).

## The whole OS: the capstone audit's findings (2026-12-05)

The capstone (Part A: build, boot and live system, the overlay, the shell, OS services; Part B: the synthesis of every
earlier report) was read against the tree as it is now. Most of Part B's list was already done in the earlier rounds
the same day (the compositor's panics and its bus, sign-in, the office suite, the everyday apps, Forge and the pro apps):
the Blocker 4 draft patch is superseded by the compositor round. What was new is below. Tested in
`capstone_round1_test.py` (67 checks); CI now runs the quick suites on every change.

- **What the build fetches (A1).** The browser and whisper.cpp are pinned to full commits in build.conf, fetched by
  id and checked; a vendored browser that isn't the pinned commit stops the build. Translate's 64 Python packages are
  pinned with SHA-256s (`--require-hashes`, resolved for Python 3.14 against a stand-in for CPU-only PyTorch, whose
  own index wasn't reachable from here: its hash was read from the index page and should be confirmed once on a build
  machine; a wrong one only leaves Translate out). First start's FFmpeg is 8.1.2 (from 8.0, which has had security
  fixes since) and must match its SHA-256 (Debian's signed upload lists the same file's sum). The fallback mirror is
  HTTPS. Optional parts that fail stop a build unless `ALLOW_DEGRADED=1`, and what's missing goes in the manifest with
  the browser's and whisper's commits. build.local.conf is announced and can't change the browser's repository or
  add an apt CA without `HUGINN_BUILD_LOCAL=1`. The bootstrap tarball is written whole and checked. With `SIGN_KEY`
  the ISO's checksum is signed. The piped bootstrap (switch-to-updates.sh) takes no other repository.
- **Ubuntu's security updates (A1-H2).** The shipped apt sources named the build's dated snapshot with stale lists
  allowed: no Ubuntu fix after the snapshot would ever have arrived. Now the build's cleanup points the image at the
  live archive and the security archive with the check back on (and stops if a snapshot address is left), the
  installer does the same on the system it installs, and the updater's regular look mends systems installed before
  (`huginn_release.live_sources`, which also reads snapshot sources, which `ubuntu_sources` didn't).
- **Live system and installer (A2).** The live polkit rule answers only listed kinds of action (installer, packages,
  drives, network, clock, accounts, Flatpak, firmware, pkexec) and only on the live medium; no account may be named
  "huginn". The live sign-in unit runs only from the medium and is taken off installed systems (installer and
  updater). The ISO carries every file's MD5 and casper checks it again at start (it was masked). Erase installs keep
  GRUB's menu a key away (2 s, hidden) and show it for 10 s after a start that didn't finish, where restore points
  are. Restore-point entries carry only plain kernel words (no quotes, $, init=, single). First start: Windows
  account names are checked before they reach root's paths, it stops after five crashes of its own (the reason kept),
  its unit is narrowed, and its status is readable by the owner's group only. Homes are made 0750 at install.
- **The overlay (A3).** GameMode's helpers are for administrators (others get a plain no, not a prompt at every game).
  Every root unit runs narrowed (private /tmp, no clock or hostname changes, no realtime; file versions also without
  network, kernel changes or a writable system); a failed update apply now shows and has an hour. The firewall: on
  unless turned off (installer), and turning it on (installer or Settings, through huginn-system-settings `firewall
  on|off`) lets the phone link, Screen Sharing and mDNS through first (they were blocked when it was on). The
  updater's build verbs refuse pkexec. One vendor address in the policies.
- **The session (A4).** The session daemon, polkit agent and clipboard watcher are started again after a crash (five
  times in ten minutes); a shell that keeps stopping gets one more start with its settings set aside and said, before
  the session ends; what it said is kept in ~/.local/state/huginn/shell-errors.log. Notification history is 0600 in a
  0700 folder, keeps nothing from apps you don't allow, keeps only "a notification from X" when Show What It Says is
  Never, and adds a line per notification (tidied every 50). The running-apps scan is off the shell's thread;
  sessiond asks logind once a tick. Launcher tiles, Today's days, months and events, widgets and desktop icons are
  named to assistive technology and reachable by keyboard. The debug stack dump is private.
- **OS services (A5).** Apps that ask to start at sign-in are asked about first (the Access card; once, and a no is
  remembered). Going back to a restore point makes the copy before moving the system aside, and every start mends a
  missing @ when exactly one @before-undo-… is there. Steam's debugging-port file exists only during Game Mode. AI
  models are checked against Hugging Face's SHA-256; its runtime folder is 0700. Sync's comments name what runs it.
- **Claims corrected.** The notes no longer call the build simply reproducible (they say what is pinned and what
  "reproducible" means), the update section says plainly it isn't signed, Maps' location is described as it works,
  Help has 59 guides, and `--demo` is described as it now is.
- **Left as they are, and why.** Signing updates (on hold, as decided). The passwordless package-install rule (asked
  for). A GRUB password (A2-F4): matches Ubuntu; full-disk encryption is the installer's answer to someone at the
  keyboard. `--bootloader-id=ubuntu` (A2-F13): Ubuntu's signed GRUB looks for its menu in EFI/ubuntu. /dev/uinput
  for the seat (A3-M5): Steam Input needs it. Split-lock mitigation off (A3-L1): games, as SteamOS does. /dev/ntsync
  0666 (A3-L2): the kernel's own mode for it. I²C for DDC/CI, GeoClue's entry for Maps, the session bus, AppArmor's
  browser profile, the Flatpak override (A3-L3/L4/L9/L10/L11): accepted. GDK_DEBUG=portals (A2-F12) is GTK 4's switch
  for the portal, not logging. /home/.versions stays 0755 (Files lists it); homes are 0750. The search walk's cap
  (A4-L3) does stop the walk (the break is in the walk's loop). The non-interactive portal screenshot (A5-L1) is the
  portal's specification. QML fault isolation (A4-M1), single-instance apps (RC11) and the two pollers (A4-L4/L5) are
  larger pieces of work for later.

## The everyday apps' leftovers, second part (2026-12-05)

The rest of the everyday report's Mediums and Lows, after the capstone round. Tested in `leftovers_round2_test.py`
(38 checks); Files, Photos, Archives, Terminal and Monitor fuzzed (250 calls each, nothing found).

- **Files.** A Replace (copy or move onto what's there) that fails or is stopped part-way puts back every file it
  had replaced and takes away what it had added: what was there is as it was, or the message says how many couldn't
  be (F-2). Staging files get a name of their own each time, made new, so a file of yours can't be one (F-6).
  Compress keeps links as links and says how many, and says what special files it left out (F-3). Undoing Move to
  Trash says when a name was taken again (F-5). New names keep endings like .tar.gz whole and treat a link to a
  folder as a file (F-8, F-9). Perforce names are written as Perforce reads them (@ # * %, F-4).
- **Archives.** A zipped link comes out as a link when it points inside what's unpacked (it was a text file), and
  is left out otherwise (A-5); after bsdtar, links that lead out are taken away whatever bsdtar allowed (A-4); the
  list of archives nearby survives a file going (A-6).
- **Photos.** Mailing a picture sends a copy without where it was taken (GPS), the original untouched (P-4); the
  library's folders are watched, so pictures added or taken away elsewhere show (P-6); Files' thumbnails are private
  (0700/0600) and go after 30 days unused (P-7, F-07). P-8: the scan cap does stop the walk (checked).
- **Terminal.** The wrapper's dangling --workdir is an error, not a loop for ever (T3), and says what it ignores
  (T7); only a leading -- is taken off a command (T4); closing a tab hangs up on its whole session (T5); titles are
  plain text (T6); Ctrl+] Ctrl+\ Ctrl+_ Ctrl+@ Ctrl+^ Ctrl+[ reach the program (T8).
- **The framework.** Recent files off means none are shown either (F-08); the clipboard's index can only name its
  own files (F-14); downloads over their limit are refused, not cut and parsed (F-11); feeds, episodes and the
  shared fetch don't fetch this computer or the network's plumbing (localhost, 169.254.x.x), also after a redirect
  (Feeds F-1, Podcasts P-1; a server of yours on the home network still works); an app's own crash is written to
  ~/.local/state/huginn/crashes (F-10); --shot says when its picture wasn't saved and survives a bad delay (F-16).
- **Tier 2.** Books keeps its place whole and says when it can't, and measures an EPUB's parts before unpacking them
  (B-1, B-2). Calendar imports a big file whole (up to 50 MB) or not at all (CAL-4). Clock's alarm changes are locked
  against each other, and an alarm missed while the computer slept is said once (CK-1, CK-2). Contacts keeps a second
  address and site for export and refuses files over 50 MB (CT-1, CT-2). Feeds' store is 0600 (F-4); Maps' places
  are written whole and 0600 (M-2); Weather's answers are capped (W-1); GE-Proton's download can't exceed its
  release's size (G-1); Monitor never pauses the compositor, shell, session helpers or itself (MO-1); Money's budget
  of 0 or less takes it away (M9); the Store's fresh shelf is by release date (P2); Sheets' filter list holds 2000
  values and always the hidden ones (S-L10); the browser update's download is https-only and capped (L3).
- **Checked, and why left.** X-1: the shared Btn, Seg, Pressable and Toggle carry the accessibility (role, name
  from their words or tip), so the fourteen surfaces aren't silent; the report searched the surfaces only. W-L2:
  Replace All is already one undo step (checked against QTextDocument). Feeds F-2 and Podcasts' plain-HTTP feeds:
  many feeds are HTTP only; they stay allowed. Authenticator L6/P1, pinentry L7, MAIL-5 (the config file is yours or
  the administrator's), Steam's extra packages (L5), the installer's resume (M9) and GRUB package check (L6), Music's
  scan cap (MV-1), Podcasts' unkeep confirmation (P-3): small, or larger than a fix; for later.
- **Office, not done yet.** Spilling (S-M4) and TEXT() format codes (S-M3), the Word round-trip gaps (list restarts,
  table borders, footnotes, comment replies, checklists), Writer's per-keystroke work (W-M4), rename and trash in the
  document lists (D-M2), crash recovery (D-M8) and screen-reader names inside the editors' canvases: each a feature
  of its own, next.

## Colour: screens' profiles, every standard, judging colour, proofing (2026-12-05)

The mockups (canvas "Huginn OS: pro apps work mode", row "Keeping Easel's look") chose 2 + 3 (the window drops its
own colour and light only while colour is judged) and 4 (colour management: proofing in Easel, a profile per screen
in Settings). The neutral "work mode" and the grey mat were turned down: Easel and Forge keep their look.

**The compositor** (`compositor/src/icc.rs` new, `color.rs`, `look.rs`, `displays.rs`, `udev.rs`, `dbus.rs`)
- `icc.rs`: primaries and white points, Bradford adaptation, relative and absolute conversions; ICC version 2 and
  4 display profiles read (colorants, `curv` and `para` curves, `desc`/`mluc`, Apple's `vcgt` as table or
  formula; LUT-only profiles are refused with what to make instead); a screen's own primaries and gamma from its
  EDID. 7 tests, against the known sRGB and BT.2020 matrices and a profile written by the test itself.
- A colour profile per screen (Settings › Displays › Colour): none (as before), "edid", or "file:<path>", kept in
  displays.json (`colourProfile`). With one, the display pass turns every window from its colours into the
  screen's (a 3×3 matrix in linear light, sRGB's curve both sides; hue-keeping for colours a narrower screen can't
  show) and the CRTC's gamma LUT carries the screen's inverted response, the profile's calibration and night light.
  So sRGB looks right on a wide-gamut screen and wide colour shows in full. Max bpc is raised to 10 meanwhile.
  Screenshots, recording and sharing still get sRGB (the whole-screen pass is left out of what they're served).
- Apps' colour (wp-color-management-v1): named primaries sRGB/BT.709, BT.2020, Display P3, DCI-P3, Adobe RGB,
  BT.601 PAL and NTSC, PAL-M, generic film, CIE XYZ, and custom primaries; transfer functions sRGB, gamma 2.2 and
  2.8, any power (1.0–10.0), BT.1886, PQ, HLG (with BT.2100's OOTF), SMPTE ST 428; luminances, mastering
  luminance and MaxCLL (HDR→SDR roll-off); ICC profiles from apps (matrix/TRC, read from the fd); all five
  intents (perceptual keeps hue, relative clips, absolute keeps the source's white). scRGB is still refused: it
  needs a floating-point composition buffer.
- One conversion pass replaces the two HDR ones (`look.rs: ColourPass`, CONVERT_FRAG): per part, decode (sRGB,
  power, PQ, HLG, linear, ST 428) → matrix → fit → encode for an SDR screen (sRGB's curve) or an HDR one (PQ at
  Settings' SDR white). HDR10 parts on an HDR screen still go out untouched. Everything converted is dithered by a
  fraction of a step; the framebuffer copy is half-float where GLES 3 has it, so a 10-bit screen isn't cut to 8.
  The screen's description tells apps its own primaries when it has a wide-gamut profile.
- Judging colour: `JudgeColour(b)` on org.huginn.Compositor (renewed every 30 s; an app's word lasts 75 s). While
  anyone judges and Settings says so (`judging-pause.on/off`, displays.json `_colour.pauseNightLight`), night
  light steps aside on every screen.
- `cargo test`: 14 pass; the shader validates as GLSL ES 1.00 (glslangValidator). The ready-built compositor in
  `prebuilt/` is for these sources.

**Judging colour in the apps** (`shell/huginn_shell.py` Theme, `apps/qml/GlassWindow.qml`)
- `Theme.setJudging(on)`: the app's tint, glow and accent go neutral (Theme.t.judging), and the compositor is told.
  GlassWindow fades the base, the light and the islands over 250 ms (none with Reduce Motion); the light fades in
  the app's own colour (Theme.t.appColour) rather than jumping to grey. Settings › Displays › "Quiet the window"
  (`quietWhileJudging`) turns it off.
- Easel judges while an adjustment layer is picked (its controls are open) or while proofing; Clips while its
  Colour tab is open.

**Easel** (`apps/huginn_colour.py` new, `huginn_easel.py`, `huginn_easel_ui.py`, `qml/Easel.qml`)
- `huginn_colour.py`: sRGB, Display P3, Adobe RGB (1998), ProPhoto RGB and Rec. 2020 written as ICC v2 profiles
  (our sRGB matches Little CMS's own to the step); the computer's profiles; transforms and soft proofing through
  Little CMS (Pillow ImageCms), cached (a 1.6-megapixel canvas: 27 ms once built).
- A document has a profile (`Document.icc`, None = sRGB): kept from a picture's embedded profile when it's an RGB
  one that isn't sRGB (a phone's Display P3 photo stays P3), in `.easel` (`profile.icc`), in the history, and
  written into PNG, JPEG, WebP and TIFF on export. Image › Colour Profile…: Convert (colours kept, pixel and smart
  layers' numbers changed) or Assign (numbers kept); Add a Profile…. The canvas is shown through the picture's
  profile into sRGB (the compositor does the rest), or while proofing, through the proofing device.
- View › Proof Colours (Ctrl+Y), Proof Setup…, Gamut Warning (Ctrl+Shift+Y): an island beside the layers (print
  profiles installed, sRGB and Display P3 screens, photo printers), the four intents, colours it can't make shown
  grey (and how much of the picture that is), paper and ink simulated. FOGRA39 is picked first when it's there.
- The bottom island says the picture's profile and bits, and has Proof Colours.
- The bug hunt had made a wide-gamut photo open converted into sRGB (Easel had no colour management then); it now
  keeps its profile instead, as Photoshop does by default, and `easel_round14_test.py` checks that (and that a
  picture without one still exports saying sRGB).
- Not yet: 16 bits a channel (every pixel routine is 8-bit; the next Easel colour round), shapes' colours on
  Convert, PSD's embedded profile.

**Settings › Displays** (`apps/huginn_settings.py`, `qml/SetDisplays.qml`): a Colour card per screen (Huginn's own
compositor only): its profile (Off, From the display, the computer's screen profiles), how many of sRGB's colours it
has, calibrated or not, bits a colour; Calibrate… (DisplayCAL, here or from Flathub, with a colour sensor) and Add
a profile… (kept in ~/.local/share/icc). While you judge colour: Pause night light, Quiet the window. Search finds
both.

**Clips** (`apps/huginn_clips.py`, `qml/Clips.qml`): every export now says Rec. 709 (matrix, primaries, curve): MLT
had been writing BT.601's matrix into HD video, and untagged files are guessed differently by every player. H.265
and AV1 can be 10-bit (Main 10). HDR grading (HLG, PQ) needs a scene-referred, high-bit-depth pipeline in MLT: its
own round.

**Image**: colord-data and icc-profiles-free (FOGRA, GRACoL, SWOP and newsprint conditions for proofing).

**Tests**: `colour_round_test.py` (48: the working spaces, conversions, proofing and gamut, a P3 PNG through
.easel and every export, then Easel in its window: proofing and the island, judging and its fade, Curves, the
profile sheet, convert and undo, assign, the setting off), `settings_colour_ui.py` (11), `clips_colour_ui.py` (13,
and real exports with melt read back by ffprobe as bt709/10-bit). Easel's rounds 11–13, its layers menu and
formats, the glass islands and Clips' round six window still pass.
## The compositor: profiles in the hardware, scRGB, the last unwraps (2026-12-05)

- **A colour profile in the display hardware.** A profiled screen's profile was always the colour pass's (a 3×3
  matrix in a shader over the whole screen): every frame took an extra pass on the graphics card, and nothing could go
  straight to the screen, games included. Now, while nothing on the screen needs the pass for itself (no app's own
  colours, no colour filter or inverted colours, HDR off) and every sRGB colour fits the screen, the profile goes to
  the CRTC's own pipeline: DEGAMMA_LUT (sRGB's curve to linear light), CTM (the matrix from sRGB to the screen's
  colours) and GAMMA_LUT (its response inverted, the calibration, night light: `DisplayProfile::lut_linear`). The pass
  then leaves the screen alone and a full-screen game is scanned out directly. Back to the pass at once when something
  needs it; to the hardware after a second without (`hw_colour_choice`, so it doesn't flip to and fro). A screen
  narrower than sRGB stays with the pass (it keeps hue where the hardware would clip: `holds_srgb`); so do CRTCs
  without the three properties or with curve sizes the blob code doesn't make (AMD's 4096 and the common smaller
  ones are covered). If a property is refused, it says so and uses the pass. `HUGINN_NO_HW_COLOUR=1` keeps the pass.
  The switch sets the properties between frames, so the frame on screen may show one frame in the other mode.
- **scRGB (HDR from Windows games under Proton).** `create_windows_scrgb` and the `ext_linear` transfer function are
  accepted and advertised (features `windows_scrgb`, `extended_target_volume`). An scRGB surface's half-float
  texture is drawn with its own program (look.rs `SCRGB`: BT.709 → BT.2020, ×80 cd/m², PQ), so the framebuffer holds
  it as HDR10, and from there the colour pass treats it as the HDR10 it now is (`Desc::as_drawn`): untouched to an
  HDR screen, rolled off to an SDR one, white at 80 cd/m². No floating-point framebuffer was needed: PQ keeps enough
  in 10 bits. As with HDR10 windows already: in the Overview and in screenshots it isn't converted.
- **The last unwraps a client, a card or a screen change could reach.** A minimised window committing a buffer
  offset (the same shape as the maximise crash), a seat a client names that isn't one, a pointer constraint gone
  before it's activated, a VR headset's lease arriving for a card just unplugged, a screen leaving the space between
  being chosen and drawn: each now does nothing instead of ending the session. The ~150 other unwrap/expect sites
  were read: they're mutex locks, data set when the object was made, start-up steps (`or_quit!` already), or follow a
  check (has_grab before grab_start_data).
- **The compositor's own tests run here now** (`cargo test`/`clippy` inside the 26.04 test root, offline from a
  fetched crate cache): 20 pass (one new: the hardware curves give what the pass gives, a P3 screen holds sRGB, a
  narrow one doesn't); clippy's 30 style notes are the same as before. The ready-built compositor in `prebuilt/` is
  rebuilt for these sources. Not tried on real hardware: the CRTC properties, FP16 dmabufs from a game and the HDR
  output need a run on a real screen (an AMD card, a P3 or HDR monitor, a game with HDR on under Proton's Wayland
  driver). Checked statically in `compositor_hw_colour_test.py` (13 checks).

## Round 3's verification: trust gates, Tempo's plugin host, the lock screen and the bus (2026-12-06)

- **Forge.** Code help for GDScript starts a headless Godot only for a project you trust (asked once; "no" holds for
  the session), and so do the studio's Godot import and the build's godot tasks; a project Forge made is trusted. The
  language-server bridge refuses a port another program is listening on.
- **Tempo: LV2 plugins in plugin-host processes of their own** (`huginn_tempo_lv2.py --host`, up to four). A plugin
  that crashes or hangs is turned off (its sound passes through), named once, and kept out until the plugins change
  (`crashed.json`); the others carry on. `HUGINN_TEMPO_LV2_INPROC=1` runs them in Tempo itself, for debugging.
- **The compositor.** logind's unlock is honoured only from a local text console signed in to after the lock began
  (killing the lock screen no longer opens the session); the lock screen runs as `/usr/bin/python3 -I` with a cleared
  environment. The window, space, dock, Overview, screen, night light, colour, mouse, layout and shortcut methods on
  the bus answer Huginn's own programs only. DEGAMMA_LUT is cleared off the hardware colour path, a half-set hardware
  profile is undone, extended linear is accepted only as scRGB. `xwm_state` returns an Option at every call site of
  the vendored Smithay; a minimised window asking to maximise is maximised where it waits. `prebuilt/` rebuilt.
- Also: the phone daemon answers only Huginn's own programs; the live installer's pkexec rule covers only apt-get and
  Huginn's helpers; Wi-Fi carried over by the installer keeps its security (WPA3 stays SAE, 802.1X never downgraded).
- Tested offscreen in the 26.04 test root: `compositor_round3_test` (41) and `tempo_plugin_host_test` (25), both in
  CI now; the compositor's unit tests and clippy there. Not on hardware: the lock and unlock with a real logind seat.

## Forge toward VS Code: debugger, reading code, search, speed, colouring (2026-12-06)

Five rounds, each measured against what VS Code does.
- **The debugger.** Breakpoints with a condition, a hit count (GDB's ignore count is N-1) or a message to log; off and
  on; on a function's name; edited in place; drawn by kind. Exceptions to stop on, as the adapter offers them. Watch
  list, values on hover and beside the code while paused, threads, run to cursor (Ctrl+F10), set a value. LLDB
  (lldb-dap) as a choice; C# with netcoredbg (fetched on request) for Godot .NET games. `code_debug_test` (86) runs
  real debugpy and GDB sessions; a real C# session wasn't run (netcoredbg isn't in the test system).
- **Reading code.** Brackets coloured by depth; semantic tokens from the language helper laid over Forge's colours and
  kept with their lines; expand/shrink selection; box selection; call and type hierarchy; CodeLens (Run Test, and the
  helper's lenses Forge can act on). Fixed: breakpoints didn't move with their code on Enter at a line's end.
  `code_reading_test` (44) uses a scripted helper, not clangd or rust-analyzer themselves.
- **Search and going places.** Files to include/exclude written as VS Code writes them, only the open files, unsaved
  changes searched as they are in their tabs, Preserve Case; Go to Implementations, Type Definition, Declaration; the
  find bar's Find in Selection, Preserve Case, $1 in replacements, Replace All as one undo. `code_search_test` (47).
- **Speed.** Typing in a 100k-line file: ~800 ms a key → 25–45 ms (the editor widened by a letter whenever the longest
  line grew, and each width change laid out every line; it now grows in steps). A minified file (a line of 2.5 MB)
  opens in 0.1 s instead of 12 s, cut and read-only, with Format It (JSON) and Open It Whole; lines over 20,000
  characters aren't coloured, as in VS Code. Ligatures off by default (JetBrains Mono shapes 2.3× slower with them).
  The terminal's lines go to QML as a row model told only what changed: 60,000 lines in 1.3 s instead of over two
  minutes. `code_speed_test` (46).
- **Colouring with VS Code's grammars** (`huginn_textmate.py`, on `python3-regex`). Oniguruma's patterns are translated
  for the regex module (17,367 of the 17,368 in VS Code's grammars compile) and run with vscode-textmate's rules
  (\G and \A, ends made from what began them, while rules, captures with patterns, injections, grammars inside others),
  a time limit per search and per line. VS Code's grammars are bundled in `apps/data/grammars` (commit 3a1b4ed of
  microsoft/vscode; MIT, each grammar's origin in its `cgmanifest.json`, licences in `ThirdPartyNotices.txt`):
  about 75 languages, Ruby, PHP, PowerShell, LaTeX and log files among the new ones. An extension's grammar is used too.
  A VS Code theme colours with all its rules. Python: about 3,000–6,000 lines a second; a long file is coloured from
  the top in the background, and an opening `"""` near the top of a long file costs 49 ms a key, the rest handed to
  that pass. Editor > VS Code's grammars turns it off. `code_grammars_test` (73).
- All of Forge's suites pass offscreen in the 26.04 test root (2-core); ci-smoke 59/59. Timings are from that machine.
  Not tried in a VM or on hardware this time.

## Easel: speed at 100% on big pictures (2026-12-06)

Measured on 4000×3000 with six layers, a drop shadow and Hue & Saturation, at 100% in a 1600×1000 window, on the
2-core test machine. At "fit to window" these were already quick (25–32 ms); at 100% they weren't.
- **While something is dragged** (a layer moved, a free transform, an adjustment's slider) the canvas puts together
  only what shows, not the 30% margin round it (a pan afterwards asks for the rest, as before); for a move or a
  transform only what changed, where the layer was and is, grown by its styles' reach, into a copy of the last frame.
  Moving a layer: 142 ms a step → 15 ms; free transform 165 → 21; a slider 140 → 21.
- **Painting on a layer with styles** was styled whole for every frame (over a second a frame at 100%); now the patch
  the dabs touch is styled with as much round it as the styles reach: 6 ms. A styled layer moved whole slides its
  styled picture, made once (when it has no mask and stays inside the picture).
- **Hue & Saturation** in one affine OpenCV pass (hue, saturation and lightness are one 3×4 matrix): about four times
  quicker, at most a shade from the per-pixel sums where the picture is solid. **Magic wand** 409 → 150 ms, **bucket
  fill** 283 → 120 ms: OpenCV's flood fill (the same region), the selection's picture made in one step.
- **Fixed:** a picture with a damaged colour profile (a damaged WebP; found by `easel_files_fuzz`) opened but couldn't
  be saved: libpng refused the profile; layers are packed without it then (the document keeps its own profile).
- Every frame while dragging or painting is checked against the slow, whole composite: exact. `easel_round16_test`
  (24); all of Easel's suites and fuzzers pass offscreen in the 26.04 test root. Not tried in a VM or on hardware.
- Still slow at 100%: moving a styled layer whose styles reach the picture's edge (84 ms a step), and the first frame
  after a change near a styled layer (layer styles are worked out in numpy).

## Easel: layer styles as Photoshop has them (2026-12-06)

Round 17. The styles sheet had five styles (drop shadow, outer glow, outline, colour overlay, inner shadow), each
painted over the layer; now they stack as Photoshop's do, and there are more.
- **Order:** under the layer the drop shadow, outer glow, an outer bevel and an outside outline; then the layer's own
  pixels, faded by **Fill**; then, only where the layer is, gradient overlay, colour overlay, inner glow, inner
  shadow, an inside outline, and the bevel's light and shade. Fill fades the pixels but not the styles: Fill 0 with an
  outline leaves the outline alone; with a gradient overlay, gold letters.
- **New styles:** bevel and emboss (inner, outer, emboss, pillow; up or down; size, soften, depth, the light's angle
  and height, light and shade colours), inner glow (from the edge or the centre), gradient overlay (eight gradients,
  angle, scale, reverse). The gradient spans what the layer holds, the same in every window and smaller copy.
- **Blends** for the styles on the layer (multiply, screen, overlay, soft light, add, darken, lighten; W3C's sums).
  Normal is the old result to the last bit. Shadows and glows still sit under the layer as Normal (not blended with
  the layers below).
- **The sheet:** looks to start from (Soft shadow, Sticker, Neon, Embossed, Pressed in, Gold letters), Copy and Paste
  Style, a Fill slider, each style's choices and blend chips. Help has a Layer styles section.
- **Speed:** styles are worked out only round what the layer holds plus how far they reach: the old five, together,
  429 → 88 ms on 1600×1000; five styles on a line of text on 4000×3000, 342 ms. The old styles' pictures are the
  same bytes as before (checked against 13e851c).
- Tested: `easel_round17_test` (31) and `easel_round17_ui` (10, the sheet clicked through in its window); all of
  Easel's suites pass offscreen in the 26.04 test root. Round 13's pan check now waits for the picture to rest (it
  was timing-dependent). Not tried in a VM or on hardware.
- Not yet: blends for the styles under a layer, pattern overlay, satin, contour curves; a gradient overlay on the
  layer being painted uses what the layer held before the stroke until the stroke ends.

## Clips: 1440p (2026-12-06)

Clips: 1440p (2560×1440) added as a project and export size. Tested offscreen in WSL (Ubuntu 24.04, ffmpeg 6.1.1): a 1440p project stays 1440p when opened, and a 3-second clip exports at 2560×1440, checked with ffprobe. Not tested: how the export window looks on screen with six size buttons, or a real 1440p export on hardware. clips_round6_test isn't in CI. Its two IAMF checks fail on ffmpeg older than 7.1, and did before this change too.

## Easel: Select Subject (2026-12-07)

Backlog item 6 (a8997da; the drag-a-box hint dropped in 0f429e7). Select › Select Subject, and a tool: click a
character or drag a box round it, and Easel selects it, edges included, ready for Copy or Cut to New Layer. Shift
adds, Alt takes away, Quick Mask tidies. Good enough for simple thumbnails; not a Photoshop replacement (item 13).
- **How:** U²-Net small (`apps/data/models/u2netp.onnx`, 4.6 MB, Apache-2.0) guesses the subject through OpenCV's DNN
  module; GrabCut fits that guess to the picture; refine_edge softens the edge. A click in a busy scene tries boxes
  growing outward from the click. Without OpenCV the tool is off; if the model can't load, it falls back to GrabCut
  alone (rougher). No new packages: the image already has `python3-opencv` for the scanner.
- **The model file** is rembg's release copy (github.com/danielgatis/rembg, release v0.0.0), sha256
  `309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8`, checked byte for byte against the download.
  `u2netp.LICENSE` holds U²-Net's Apache-2.0 and rembg's MIT licences, the source and the sha256.
- **The user's verdict** on their own game screenshots (5 pictures, 7 tries, 0.2–2.4 s each): usable for Keanu, the
  Skyrim logo and the single woman from the group; rough for the small Cyberpunk character (ground at the feet) and
  the group of four (edges); failed for the fighting scene (one of two characters found) and the spriggan, where the
  box failed and the click worked. The worker's own score (box clean 6 of 7, click 3 of 7) overstated the box; neither
  gesture is clearly better, so the tool bar no longer favours one. `easel_subject_test`: 23 of 23 with
  OpenCV, 5 of 5 without (the rest skip). With Ubuntu 26.04's own `python3-opencv` 4.10.0+dfsg-7ubuntu5 and
  `python3-pyside6` 6.10.2 (a scratch 26.04 root): the model loads and is used, and the test passes 23 of 23.
- Not yet: groups, overlapping figures and busy backgrounds need manual cleanup or Quick Selection and Refine Edge;
  characters the same colour as the background; dark scenes. A bigger model is backlog item 13, long-term. Not tried
  in a VM or on hardware.

## Sunna OS: the new name, painted scenes, Files' sidebar, the sun mark, Follow the sun (2026-12-11)

Huginn OS is called Sunna OS from here on (dd8bf88, 31e878a, 9732c6a). The browser keeps the name Huginn, and the
code keeps its own names (`huginn_*`, `org.huginn.*`, `/usr/share/huginn-*`, the `huginn-os` branch); AGENTS.md says so.
- **The rename** went through every Python string (not docstrings), QML string, help page, .desktop line and the
  README with a tokenizer-aware script, leaving identifiers, the browser's own text (pages, tabs, bookmarks, Sync, its
  updates), lone "Huginn" strings and the KEEP list (Huginn Backups, Huginn Hotspot, Huginn lighting…). Manual: the
  image's name (build.conf, /etc/issue), the shell's default app name, polkit's fallback, the pointer and icon themes'
  names. smoke 59 of 59; the 14 CI suites and 25 others matched the untouched tree's results.
- **Painted scenes** (9240e48, efe7dba, 55e3c86): nine wallpapers (Haust, Myrkviðr, Yggdrasil, Sunna, Hvergelmir,
  Draupnir, Sköll, Miðgarðr, Ginnungagap) as depth layers painted once on the graphics card (SceneWallpaper.qml) and
  slid by each scene's own camera move, with the particles drawn every frame and the sun following sunrise and
  sunset. Settings › Appearance › Wallpaper › Scenes picks one (`scene:<name>`). The 18 compiled shaders and 18 stills
  are in the kit (2.9 MB, so every update carries them). scenes_test 25 of 25. Compared under Xvfb with Mesa against
  the scenes' own compositor (within 1/255); under 10 fps painting it falls back to the still. Not on real hardware.
- **Files** (11939f1, 542ee39): the places, drives and Trash down a sidebar (icons only below 680 px), the folder in a
  pane beside it with the path and tabs at its top and the count and Show Hidden Files at its foot, as the first R1
  mockup. Tabs, drives (eject, unlock), drag and drop and the selection actions stay. daily_driver_test now checks the
  sidebar (59 of 59); files_unlock_background_test, a11y and smoke pass. Looked at offscreen, not on a real desktop.
- **The sun mark** (514d1bc): a white sun half risen over the water, in amber and coral; the browser keeps the raven.
  Only the mark's icons were drawn again (a full make-icons.py run would rewrite ~198 others). The boot screen has
  the mark, Sunna's fjord at night behind it and an amber line. Not seen on a real boot.
- **Follow the sun** (149505a): Settings › Appearance › Light, Dark or Follow the sun (light from sunrise, dark from
  sunset, by the time zone's city or set times; Gradually or At once; the scene following the sun; waiting while
  something is full screen). The shell's SunFollower acts when the sun turns, so Light or Dark picked by hand holds
  until the next turn. Gradually fades a picture of the whole screen over the new look on Sunna's own compositor; under
  KWin it switches at once. sun_follow_test 48 of 48; the fade ran in a test window offscreen, not on the compositor.
- Same as before these changes, and not from them: compositor_hw_colour, compositor_round3, osupdate (the ready-built
  compositor's notes don't match its sources), icon_coverage and ship each fail one check on the untouched tree too.

## The front page, credits, and the last of the old name (2026-12-11)

- **README** rewritten for people who aren't developers: the logo, a one-line pitch, the desktop at sunset, why Sunna
  (one look, light by day and dark by night, everything included, safe to keep using, private by default), a gallery
  of 16 pictures, the nine painted scenes, what's in it with today's app names (Forge, Lookout, Muninn, Hangar,
  Valhalla, Bifrost, Flipbook, PDF Reader), an honest "where it stands", and how to try it. The build details, the
  repository and the tests are in a "For developers" fold.
- **CREDITS.md** names everything: who made it (Valkyrii070; Claude, Codex and Antigravity as coding agents), what's
  built from source or shipped in the repository (with VS Code's grammars and the U²-Net model, which the old list
  missed), fonts, everything from Ubuntu's archive by area (Tempo's LV2 plugins, Tesseract, QEMU, Orca and more),
  what's downloaded on request (Godot, PyTorch for Translate, SteamCMD and butler, themes from gnome-look.org), every
  online service (with GeoNames behind Open-Meteo's place search, the account and AI services), and trademarks.
- **Pictures**: from the preview on a Linux computer (the shell under Xvfb with Mesa for the painted scenes, the apps
  offscreen, the sign-in and lock screens from their tests), as a sample account, Astrid Berg; 1.3 MB in all. They and
  `docs/social-preview.jpg` are `export-ignore` in .gitattributes, so codeload's tarballs (and Software Update) leave
  them out; nothing an update installs lives in `docs/`.
- **The old name**: the sign-in and lock screens' "HUGINN OS" (and its preview in Settings › Sign-in Screen) now say
  SUNNA OS; the rename had matched "Huginn OS" but not capitals. The three hidden entries (Shell, Session,
  Authentication) are named Sunna.
- **A bug in Follow the sun**: a sunrise set to 00:00 made the painted scenes use 07:00 (the wallpaper read 0 as no
  time). sun_follow_test checks it (49 of 49).
- The repository's description on GitHub says Sunna OS. The social-preview card is in `docs/social-preview.jpg`; GitHub
  takes it only by upload in Settings › General › Social preview.

## CI green again (2026-12-11)

CI had failed on every push since 3 December (last green: 5f9daab, 30 November). Two causes, neither in Sunna's code:
- **smoke**: Camera, Podcasts and Voice Recorder couldn't load Qt Multimedia's QML plugin: `libva-drm.so.2` missing.
  GitHub's ubuntu-24.04 image stopped carrying libva-drm2 then (nothing in the repository changed that day). The
  workflow installs libva2, libva-drm2 and libdrm2 now. Reproduced here by moving the library away: the same three
  apps failed with the same message, and pass with it back.
- **tests**: code_speed_test (in CI since Forge round 5) times a terminal taking in 20,000 lines, and CI had no
  `pyte`, so the Terminal had no screen and the test stopped with a traceback. The tests job installs python3-pyte,
  and the test says "skip" for that part where pyte is missing instead of stopping (42 checks without pyte, 46 with).
- Checked here on Ubuntu 24.04 with python3-pyte: the 16 CI suites all pass (the compositor and update suites too,
  since today's ready-built compositor) and smoke is 59 of 59. AGENTS.md's list of CI suites now has all 16.

## Releases: dev, stable and promoting (2026-12-11)

Installed computers used to update from `huginn-os`, the branch every agent pushed to, so one bad push reached
everyone. Now there are two steps.

| Branch | What it is | Who moves it |
|---|---|---|
| `dev` | Where finished work lands | Agents, after their checks (AGENTS.md §8) |
| `stable` | What installed computers update from | You, with the promote command |
| `huginn-os` | The old name of the update branch, kept as an exact copy of `stable` for computers that still follow it | The same command, in the same push |
| `hotfix/<name>` | An urgent fix made from `stable`, only when `dev` holds work that isn't checked yet | Whoever makes the fix |

**Promoting.** Wait until the commit at the tip of `dev` is green on GitHub, then:

    gh workflow run promote.yml -f sha=<the whole commit id>

or, without GitHub's `gh` program: on GitHub, Actions › Promote to stable › Run workflow, and paste the commit id.
`.github/workflows/promote.yml` then stops unless all of this holds for exactly that commit:
1. CI's lint, compositor, smoke and tests jobs passed for it, on `dev` or a `hotfix/` branch. (GitHub checks only the
   last commit of each push, so promote one of those.)
2. The update suites pass, and so do the deeper suites in `.github/promote-suites.txt`. A suite that fails is run on
   today's `stable` too: if it fails there as well it's reported but doesn't stop the promotion, since this commit didn't
   break it. The update suites (marked `always`) must pass whatever happens.
3. Everything in `prebuilt/` is for that commit's sources. Otherwise computers would quietly keep their old compositor,
   Qt look or GTK menus. Rebuild the ready-built part on `dev` first.
4. `stable` and `huginn-os` can move forward to it. They are never rewound.

Then both branches move to it in one push, and CI runs on `stable` with the package lists checked against Ubuntu 26.04.
That last run comes after the move: if the package lists fail there, put it right on `dev` and promote again.

**If it passes everything and GitHub refuses the push.** A workflow's own token may be refused when the commits change
files in `.github/workflows`, or when the branch rules don't let the workflow push. The run prints the one
`git push --atomic` line to run yourself; the checks have passed by then.

**An urgent fix.** Normally through `dev`. If `dev` holds unchecked work: make `hotfix/<name>` from `stable`, commit the
fix, push, wait for CI, promote that commit, then merge `stable` back into `dev` (a merge, not a rebase), or the next
promotion from `dev` is refused.

**A bad release.** Never rewind `stable`. Undo the commit with a new one (`git revert`) and promote that. Computers that
took the bad one get the undoing at their next look. On one computer, Software Update's Go Back undoes the last update.

**Where a computer gets its updates is its own.** An update can't change the repository, and can change the branch only
from `huginn-os` to `stable` (`ALLOWED_MOVES` in `apps/huginn_osupdate.py`; `scripts/tests/osupdate_origin_test.py`, 40
checks). Anything else is ignored, logged, and shown in Software Update. The version being installed runs its own copy of
the updater, so the installed copy checks again when that has finished. Computers noting the repository's old name
(HuginnOS) keep it; GitHub answers to both. This stops a wrong or careless edit, not a hostile commit: updates still
aren't signed, and what they bring runs as root.

**Still to do, in this order:**
1. On GitHub: protect the branches and make `dev` the default one.
2. Let computers take one update that has the pinned updater above, while `config/update.conf` still says `huginn-os`.
3. Change `config/update.conf` to `branch: stable` on `dev` and promote it. In a VM, install from an old image, update
   twice, and check `/usr/share/huginn-os/SOURCE` says `stable`.
4. Signing, at public release.

Checked here on Ubuntu 24.04 in WSL: the updater's tests, and the workflow's checks run by hand against this repository.
Not checked: `promote.yml` has never run on GitHub, and no installed computer or VM has updated this way.

## Sunna OS's logo: the sunrise arc (2026-12-12)

Sunna OS has its own logo, chosen on the design canvas: the sun half risen over the water, under an arc of light, with
a spike rising through the arc. It comes in three versions for three ranges of size (large from 128 px, medium from 56
to 128, small up to 48), each in colours for dark and for light backgrounds. All of it is in `branding/sunna-os`, with
its README (sizes, colours, the Saira wordmark). `branding/huginn-os.svg` and `huginn-os-small.svg` are now copies of
the large and small `on-light` logos.
- **Where it shows:** the boot screen (`make-plymouth.py` draws `logo.png` from the large `on-dark` file), Welcome's
  first step (large, 168 px, in the colours of the light or dark look), Settings › About (medium) and the installer's
  first page (medium, above "Welcome to Sunna OS"; left out when the page is under 470 px tall, as on 1366 × 768, where
  the step needs the room). They read it through `osLogo`, which is now the large `on-dark` SVG in
  `/usr/share/huginn-os/branding/` (falling back to the app icon), and swap `-large-`/`-on-dark` in its name for the
  version they want. `make-icons.py` copies the six logo files there.
- **The app icon** (`huginn-os`, and `start-here`/`distributor-logo` in the Sunna theme) is the medium logo on the
  smoked-glass tile, its peak in white, in the logo's gold and orange. As last time, only the mark's icons were drawn
  again; a full `make-icons.py` run still rewrites ~195 others whose committed copies are older than the script.
- SDDM's fallback theme shows the small `on-dark` logo. Sunna's own sign-in screen shows no logo, as designed.
- README: the logo at the top (dark or light, following GitHub's look), badges in its colours.

Checked here (Ubuntu container, Python 3.12, PySide6 6.12.1, offscreen): smoke 59 of 59; boot_pointer, capstone_round1,
daily_driver, everyday_round1, gamemode_app, included, installer_dock, installer_gaps, lhdc, named_apps, osupdate, signin
and a11y give the same results as the untouched tree (all pass); icon_coverage fails its GTK check on both (no GTK here).
Welcome and About were looked at in light and dark, the installer at 1280 × 800, the boot screen as its pictures laid
together, not on a real boot. Not on real hardware.

## huginn_app.py: one file per app (2026-12-12)

`huginn_app.py`, the program that starts every app, had grown to 7,237 lines with the workings of 13 apps in it. It is now
526: the list of apps, `main()`, and the facts Settings › About shows. Nothing on screen was meant to change (backlog item 55).
- **Where things are:** each app's workings are in `huginn_app_<name>.py` beside it: calendar, files, documents (PDF
  Reader), notes, photos, terminal, screenshot, archives, media (Music and Media Player), calculator, clock and store.
  `huginn_app_thumbs.py` has the small pictures Files and Photos draw, and `huginn_app_core.py` the file and Trash
  helpers, with no Qt. The files sit beside `huginn_app.py`, not in a folder, so the build and Software Update carry them
  as they are.
- **Loading:** an app loads only its own workings. `huginn_app.X` still works for every old name. The split files never
  import `huginn_app`; `app_split_test.py` checks that, and that none takes its own path for `huginn_app.py`'s.
- **Background programs** (accounts, the session service, the sign-in widgets, the shell) load Calendar alone, where they
  loaded every app: 8 to 27 MB less in each, measured in test processes.
- **Starting an app:** Fonts, Calculator and Files start about 80 to 105 ms sooner and peak 21 to 23 MB lower.

Checked here (Ubuntu 24.04 in WSL, offscreen): smoke 59 of 59; 74 suites one at a time, none failing that didn't before
the split (9 fail on both); 600 random commands in each of 13 apps (`apps_fuzz.py`, walled off from real files and the
network) with the same results as before; an update and Go Back in a throwaway folder, every file put back exactly.
Not checked: a real or VM update and Go Back; visible windows; a real screen capture (Screenshot, Authenticator's scan);
Terminal with a real shell (`pyte` isn't installed there); real hardware.

## Queue 6: Forge's safety, the sync key, and saves that survive a crash (2026-12-12)

- **Forge** (backlog 64-66): it asks before starting language tools for a folder it hasn't seen. Cloud AI is asked about
  once per conversation, with what will be sent on show; anything that looks like a secret is hidden, and as-you-type
  suggestions from a cloud model are off until turned on in the panel. The TypeScript, C# and npm-based helpers are exact
  versions checked against `apps/data/forge-npm-lock.json` or a fingerprint in the code, with npm's install scripts off.
- **Sync's key** (67): the group key is kept in the desktop's keyring and is no longer written to a file when the keyring
  doesn't answer. `KeyKeeper.ask` tells a locked, empty, missing or silent keyring apart with `busctl`, which opens no
  window and shows no secret. `Sync.move_key` takes an older version's file into the keyring: saved, read back, and the
  file removed in a later start-up after another read. Two different keys: the one that opens what was last synced here is
  used; if neither does, sync pauses and both are kept. **Not to be promoted until a real keyring has been checked**
  (item 88). The browser still has the old fallback.
- **Photos, Office and Easel** (72-75): `huginn_store` gained `staged_write` (a safe save you can stream into) and
  `copy_file` (a copy checked against its source, that can refuse to replace a file). photos.json, the kept originals,
  Office's "(original)" copies, and every Word, Excel, PowerPoint and Easel save use them. A place with no permissions to
  set, such as a network share, can still be saved to.

Checked here (Ubuntu 24.04 in WSL, offscreen), with stand-ins for keyrings, AI services and package managers, and
throwaway files: each area's suites and the smoke test of every app. Not checked: a real keyring, its window or signing in
by itself; a real power cut; a real network share; a real cloud AI service; running the language helpers; visible windows;
real hardware.

## Queue 7, first part: changes that stay when two programs save at once (2026-12-12)

- **Settings, Calendar, Contacts and sync** (backlog 70, 69): `huginn_store` gained `locked` (one change to a file at a
  time, across programs), `update_json` (read, change and write under that lock) and `Later` (the same on a thread of its
  own, so a window never waits). Each program changes only what it means to. When one event or person was changed on two
  computers, both versions are kept. Sync no longer takes a lost or damaged file for everything in it being deleted.
- **Easel** (76): saves, and the recovery copy every 90 seconds, are packed and written on threads of their own, from
  `Document.still()`. Saves never overlap, changes made meanwhile stay unsaved, and closing waits or asks. Exporting
  still happens on the window's thread (item 94). Don't promote `828d8f2` alone: it undid the Forge fix `412c5f5` by
  mistake, and `26118af` put it back.
- **Forge** (79-81): a save straight over a file (its folder takes no new ones) makes a full copy first, puts the original
  back if the write fails, and removes the copy after a good save. AI Apply never replaces a file that appeared since the
  suggestion. A failed or cut-off extension update puts the working version back.
- **Files and Drives** (71) share `files.json` under one lock. A drive still ejects when its setting can't be saved.
- **Games** (82) checks that Steam is closed right before each write to Steam's files, and edits its own entries in place,
  leaving the rest of the text as it was. A change made while Steam is open waits in Games.

Checked here (Ubuntu 24.04 in WSL, offscreen), with throwaway files, made-up Steam folders, drives and extensions, and
several real processes saving at once: each area's suites and the smoke test of every app. Not checked: real online
accounts, two real computers syncing, real Steam, a real drive, a full disk, visible windows, real hardware.

## Queue 7, second part: moves, themes, two windows and Tempo's recovery copy (2026-12-13)

- **Files, Trash and Backup** (backlog 83): data is forced to disk before an original or an older backup goes. The helpers
  (`fsync_file`, `fsync_dir`, `copy_stat`) are in `huginn_app_core.py`. On a drive that ignores capitals, two names that
  differ only by capitals are told apart when moving; a backup keeps the first and counts the other as skipped, along with
  files the drive can't hold. A full or failing drive still stops the backup. Don't promote `73ab08a` alone: it can lose a file.
- **Themes** (84): `huginn_look.py` writes KDE's and GTK's files through `huginn_store`, changing only its own lines.
- **Clips, Flipbook and Tempo** (77): an open project is held with a kernel lock, which a crash lets go of, and its file is
  checked for changes before each save. The second window saves to "(my changes)". Where a drive has no locks, only the
  check for changes protects it. A recording that can't be copied is used from the original song's folder, in Undo too.
- **Tempo's recording editor** (78): recovery copies are in `~/.cache/huginn/tempo/autosave`, written on a thread of their
  own 30 seconds after an edit, and not while playing, recording or drawing. At most three from crashes are kept.

Checked here (Ubuntu 24.04 in WSL, offscreen): each area's suites, the smoke test of every app, processes killed part-way,
and moves and backups to a Windows drive. Not checked: a real power cut, a full disk, real USB or network drives, a real
KDE session, real sound or a microphone, visible windows, real hardware.

## The image keeps each file's own group (2026-12-13)

`scripts/build.sh` packed the image with every file in the group root. The lock screen's password check (`unix_chkpwd`)
needs the group shadow, so the right password was refused (backlog 152). Files now keep their own owner and group, only
what came from the builder's own account (1000 and up) is given to root, and the build stops if the packed password check
has the wrong group. Checked in a live virtual machine with the build's own lines on its real files, and by
`image_owners_test` (it needs squashfs-tools). Not checked: a whole image built this way, or an installed computer.
Computers installed from an older image keep the fault: Software Update doesn't repair it.

## The desktop reaches the password store, and the image's compression (2026-12-13)

- **The desktop is on the account's own message bus** (`huginn-desktop-session`, backlog 88), where signing in opens
  gnome-keyring. It used to run on a private one, so saving a password waited two minutes and failed. If the account's bus or
  systemd behind it doesn't answer within a few seconds, the desktop starts on a private bus as before, without the password
  store. The account's bus outlives the desktop, so the desktop ends what it started at sign-out, and at the next sign-in if
  it was cut short. Variables from a person's own `.profile` no longer reach apps that a portal opens. Game Mode keeps its
  private bus.
- **Compression** (153): `scripts/build.sh` gave mksquashfs its compression after `-e`, which takes everything after it as
  names to leave out, so images were gzip. They are now what `config/build.conf` says (zstd, level 19), or the build stops.
  The kernel files stay in the image, as they always have.

Checked: in live virtual machines from the 6 December image with the new session files put in: password sign-in, saving and
reading a password, signing out and in, a bus that never answers, the lock screen's password check. The packing on a tiny
image, and its options with Ubuntu 26.04's squashfs-tools. Not checked: a whole image built from `dev`, an installed
computer, a real restart, real Steam, real hardware.

## One set of colours, safer exports, and feeds that can't reach the home network (2026-12-13)

- **Colours** (backlog 138-140, 142): danger, warnings, good news, the dark behind a sheet and words on a coloured button
  come from `Theme.t` (`danger`, `caution`, `success`, `scrim`, and `onDanger`, `cautionText`, `successText` for words), so
  they follow light, dark and high contrast. Colours that are content stay as they were: Git's marks, swatches, curves, map pins.
  Settings' pages keep a fallback (`Theme.t.success || Theme.t.accent`), as a page can be newer than the program showing it.
- **Exports** (110): Writer, Sheets, Slides, Clips, Flipbook and Tempo write an export beside the old one, check that it isn't
  empty, and only then replace it. A set of files is finished completely before the first is replaced.
- **Feeds** (121): each address, and each one it redirects to, is looked up once, checked, and that same address is
  connected to. A private address works only when the person typed it. Feeds connects directly, so a proxy set in the
  system isn't used. Episodes are checked too, but the sound player then makes its own connection.

Checked here (Ubuntu 24.04 in WSL, offscreen): the areas' suites, the theme tests and the smoke test of every app. Not
checked: exports on a full disk or cut short by a power cut, real home networks and feeds, visible windows.

## Integration wave: a copy-only drag is copied (2026-12-13)

The desktop and the dock's stacks moved whatever was dropped on them, also when the app it came from only offered a copy. A
photo dragged out of Photos would have left Pictures. Such a file is now copied, on a thread, and gets a number when its name
is taken. Files from apps that allow a move still move. Checked offscreen with made-up drops on the desktop's page (the dock's
tile has the same rule, not tried on its own); not checked: a real drag between two windows.

## Lists and the Installer from the keyboard (2026-12-13)

Lists, the windows' own buttons and the Installer work from the keyboard (backlog 143, 144, 151). `PressRow` is a `Pressable`
in a list (arrows, Home, End, Return, the Menu key) and `PressList` a long list with one Tab stop: new lists use them. In the
Installer, each new step puts the keyboard on its heading, never on the button that installs.

Quick clicking through Continue could press Erase and Install the moment the last page appeared. Install now ignores presses
for the first 0.7 s of that page. The wait is a timer and not the time of day, because the live session corrects its clock when
Wi-Fi comes up: a clock put back two hours would have left Install doing nothing for two hours.

Tested offscreen in WSL (`press_rows_test`). Not tested: a visible window, a real screen reader, a real installation.

## Integration wave: dragging out, and pictures into Writer and Sheets (2026-12-13)

Screenshot and Easel have a handle that drags the whole picture to a folder or another app, offered as a copy only; a click on
it copies the picture. Writer and Sheets take pictures dropped on them, and one Undo takes a drop back. Sheets keeps pictures
in `.hsheet` and `.xlsx` files and prints them in PDFs (`huginn_sheet_pictures`). What another app only lent for a drag is
copied by Clips and Tempo, into a Media folder beside their projects, so a project doesn't lose it.

What can come in is a file anyone made. Dropped files and the pictures in `.xlsx` files go through `huginn_dropin`: ordinary
local files only, limits on bytes and pixels, at most 20 at once, and nothing is fetched from anywhere. Pictures in `.hsheet`
files get a smaller check (a PNG or JPEG inside the file, whole base64, a length limit) and aren't drawn first: one damaged
inside may not show, but the workbook still opens and can be exported. A damaged one that can't be read is left out, and said.

A JPEG or PNG is kept in a document as it was, unless it's on its side or larger than 2400 pixels. So a photo keeps its hidden
details, including where it was taken, and whoever gets the document gets those too.

Tested offscreen in WSL. Not tested: a drag between two real windows, and opening the Excel file in Excel itself.

## Integration wave: one Save window for the apps (2026-12-13)

`Picker.save` asks where to save in the desktop's own Save window, as `Picker.open` does for opening. It writes nothing. The
answer comes from another program, so it's checked: one whole path on this computer, to a file or a free name in a folder
that's there; not a web address, folder, device or pipe. A name typed without an ending gets the chosen kind's. If that would be
a file already there, the window opens again with the whole name and asks.

The Save window's own "Replace it?" could be answered after the name or folder had changed, and then replaced a file nobody
was asked about. The question goes away now when either changes, and Replace only takes the file it asked about.

Tested offscreen in WSL (`picker_save_test`, `replace_ask_test`). Not tested: a real session with the portal running.

## Integration wave: dragging out of Clips and Tempo, and one colour panel (2026-12-13)

A film can be dragged out of Clips' library, and a song or one region's sound out of Tempo, to a folder or another app, or
copied with Ctrl+C. Clips hands over its own file, to be copied only. Tempo makes a WAV in the private shelf of
`huginn_dragout`, which is emptied of anything older than a day, and nothing is left in Music.

Easel, Clips' titles, Flipbook, Writer, Sheets and Slides share one colour panel (`ColourPanel.qml`, `huginn_colour_panel`):
mix a colour, type one, take one off the screen, or use one that was used lately in any of them. Each app keeps its own
swatches, and Slides' theme colours still follow the theme. The recent colours are one small file, changed under
`huginn_store`'s lock; if it's damaged it starts afresh. The portal has the person click and answers with one colour, never a
picture of the screen. An answer that comes after the panel closed, or when something else is selected, is dropped.

Forge's own folder browser and its typed paths are gone: it uses `Picker`. A folder on another computer is still typed, as the
portal can't see it. Folders opened before are commands now ("Open Recent: …").

Tested offscreen in WSL. Not tested: a drag between two real windows, a colour taken off a real screen, and two apps adding a
recent colour at the same moment. `easel_round6_test` hung once and not again in 300 runs: backlog 160.

Backup, Shortcuts and Games ask in the desktop's windows too. Backup refuses a place inside "Huginn Backups": it would start
from nothing and hide the backups made so far (a setting already saved that way still works). Games refuses a file that isn't a
program, dropped ones too. In Shortcuts a chosen path is used as it is, while a typed one can still hold {date}, {drive} and ~.

Flipbook and Easel ask in the desktop's windows as well. Flipbook's "Save In Another Folder" is now Save As, with a name, and
replaces a file only when the person said so; a file open in another Flipbook window isn't replaced. Easel's own file browser is
gone. Merge Photos in Easel opens again: it shared a name with Merge Down, so the menu merged layers instead.

Fonts unpacks a .zip in a folder of its own first, so a damaged one can't remove a font that was installed. Scan says how many
pictures it couldn't read or left out. Feeds, Money, Messages, Mail, Passwords and Contacts read a chosen file through
`huginn_dropin.read_file`.

## Integration wave: edit in Easel or Tempo, from Clips (2026-12-13)

A picture picked in Clips opens in Easel, and a sound in Tempo, with a button or Ctrl+Shift+E. Each time it's saved there, the
film has the new version, as one step of Undo. The original is never changed. Easel's layers are kept for the next edit.

- `huginn_handoff` makes a working copy in a private folder, starts the other app on it and looks at that file once a second.
  There is no new D-Bus method. `huginn_clips_edits` is what it means for a film.
- What comes back may have been written by any program of this person. It's opened once and not through a link, has to be an
  ordinary file of theirs of a sensible size, and only a copy of it is read. A damaged one is said, and the last good version stays.
- A project from someone else can't name a file to bring in: its list of edits only holds names inside Clips' own folder.
- A sound goes as WAV, as Tempo can always save that. One that comes back shorter gets silence at its end, so nothing moves.
- Every version stays in Videos/Clips/Media, with its layers. Nothing deletes them, so many saves of a big picture take space.

Tested offscreen in WSL with Easel's and Tempo's own code for opening and saving (`handoff_test`, `clips_edit_in_ui`).

## Integration wave: drags tried with a real mouse (2026-12-13)

In a virtual machine (VirtualBox, no 3D, the image of 2026-12-06 with that day's `dev` installed over it), on the real desktop:

- Worked: a photo from Photos to the desktop and into Easel as a new layer; Easel's Drag button to the desktop; a picture from
  Files onto Sheets, which can then be moved. The originals stayed as they were.
- Found and fixed: on the live system ("Try it first") every drag inside Files copied instead of moving, and a short one in the
  same folder left a "name copy". A file there has another device number than its folder, and Files took that for another drive.
- Seen: frames that stay half drawn when movement stops (backlog 161).

Tried later the same day, with the newer `dev` installed over the same image:

- Worked: Edit in Easel and Edit in Tempo from Clips, several saves and Undo; Easel's Save window; a colour taken off the screen;
  Clips' footage onto its timeline, and footage, captions and a look from a folder outside Videos; Tempo's and Screenshot's Drag
  button to the desktop; a picture from Files and one from Easel into Writer. A drag that ends where it began adds nothing.
- Found and fixed: the Screenshot app got no picture. The portal had taken it, but asked through Qt its answer can't be read in
  Python, so it's asked through GLib now, as Picker does.
- Found and fixed: on GLib's connection the portal didn't know the app, so it asked "Allow Apps to Take Screenshots?", and one
  "Allow" would have counted for every program without a name. `huginn_portal_name.said_who` says the name first, for Picker and
  the colour panel too.
- Found and fixed: a question closed while it waited its turn opened a window for nobody later, and every other app's Open window
  waited for that one.
- Found and fixed: after a permission question the next Open window was as small as the question. The desktop keeps sizes by a
  window's name, and the portal's windows shared one.
- Not tried: anything on a real computer, two screens, a touchpad, and a drag out of or into an app from the App Store.

## Integration wave: what hostile files could do (2026-12-13)

Antigravity attacked the new ways in. Refused as they should be: links, pipes, folders and huge files put in a working copy's place.
Four faults were found and fixed, each with a test that fails without the fix:

- A file where Videos/Clips/Media should be kept Clips busy for ever. The folder is made first, and looking for a name ends.
- A small .easel file could fill the memory. Easel counts every part as it unpacks it, and never trusts the size a zip claims.
- A place that changed after the Save window (the folder gone, the file now a folder or a link) is refused by Flipbook and Easel.
  The work stays open. Before, the folder was quietly made again, or "name 2" written beside it.
- The thumbnails in Files had the same weakness as Easel: opening a folder was enough.
  Files and Photos now have limits too (`huginn_thumb_files`, `huginn_unpack`): only ordinary files are opened, what is unpacked is
  counted, and a web page, a drawing or a film shows nothing but itself. 106 ordinary files looked the same as before, to the pixel.

## Integration wave: the last things found with a real mouse (2026-12-13)

In the same virtual machine, 1280x800, with the compositor built from this code:

- Search everything (Super+Space) finds a Clips project and an Easel picture by name, and Return opens each in its own app.
- Found and fixed: giving a new film its name before anything was in it was refused, and the old name came back. It had no folder
  to rename yet; its first save now makes one with that name.
- Found and fixed: the first picture made or opened from Easel's start page had the "New picture" box over it. The start page counts
  as that box and never ended. The test cleared it by hand first, so it never saw this.
- Compositor, found and fixed: frames left half drawn (161), a second window partly off the screen (162), and a window opened smaller
  than it says it can be (163). Where the driver can't wait for a frame to be finished, the compositor now does. That can cost a
  little speed there; it wasn't measured. `prebuilt/` is rebuilt from these sources.
- Not tried: a real graphics card and two screens.

## The ISO that only flickered (2026-12-14)

On the test PC the ISO of 2740bc2 went back and forth between the wallpaper and a black screen, with no installer. It did the same
in a virtual machine. The compositor was running; nothing could connect to it.

- **Cause**: `qt6-wayland` wasn't in the image. Qt only recommends it, the image is built without recommends, and no package list
  named it. The shell, the session's services and the installer each stopped with "Could not find the Qt platform plugin wayland".
  Once the shell had stopped too often the session ended, and the live drive, which signs in by itself, began again.
- **Since when**: the images of 2026-12-06 to 2026-12-09 have it and about 115 other packages that no list asks for, most of them
  left from building (compilers, headers), so they probably came from a build folder that had been used many times. Both images
  of 2026-12-13 lack them all. The first of those was made before the last changes to the compositor, which had no part in it.
- **Fix**: `qt6-wayland`, `qt6-svg-plugins` (icons), `sound-theme-freedesktop` and `pinentry-curses` are named in
  `config/package-lists/20-desktop.list`. `scripts/check-image.sh` looks for what the desktop can't start without, and the build
  makes no ISO when something is missing. Software Update puts in listed packages, so installed computers get them too.
- **Why no check saw it**: they run the apps without a screen and without the image, and the virtual machine had an older image with
  the new code put over it. A finished ISO has to be started once before it goes to a computer (backlog 173).
- Tried: the broken ISO in a virtual machine with only those packages added. The installer came up and stayed, "Try it first"
  opened the desktop, and Files opened. No other library was missing for anything of ours. Not tried: a new ISO, a real computer.

## The slower desktop on the test PC (2026-12-14, not solved)

Installed from the ISO of 757b324, the desktop feels slower than with earlier builds. The cause isn't known. What was looked at:

- **Packages**: the images of 6, 9, 13 and 14 December have the same Mesa, Vulkan, libdrm, graphics firmware and Qt.
  The kernel is 7.0.0-48 since 9 December and was 7.0.0-44 on the 6th. No part that draws on the graphics card was lost.
- **Compositor, in a virtual machine without a graphics card**, dragging a window: 25 to 28 ms a frame as built, 25 ms without its
  four last changes, 25 ms with the compositor of 9 December, and 25 ms on the system of 9 December. So at most 3 ms, which says
  nothing about a real card. The wait for each frame is only used where the driver can't say when a frame is done.
- **In the background**, hands off: the shell 1.4 % of a core, the compositor 1 %, and no frames drawn. Not tried: a home folder
  with many files, or the downloads after a first start.
- **Measure with a fast mouse.** At 28 moves a second a first comparison seemed to show the new system half slower; it only showed
  one frame for each move. At 200 moves a second the two are alike.
- `scripts/bench_lag.py` writes a report on an installed computer, and can put an earlier compositor in place until the next restart.
  It was tried in the virtual machine on the images of 9 and 14 December, with all its compositors. It has no suite of its own.
