# Sunna OS — UI/UX Consistency Audit

- Date: 2026-12-13
- Branch and commit audited: `huginn-os` at `07b1982`
- Scope: every QML file in `apps/qml/` (138 files) and `shell/qml/` (49 files), judged against `tokens/tokens.json`, the `Theme.t` map built in `shell/huginn_shell.py:301-344`, and the shared components (`Btn`, `Card`, `Field`, `GlassWindow`, `Label`, `Pressable`, `Seg`, `Toggle`, `ToolBtn`, `TextBox`, and friends)
- Status: report only. No code was changed for this audit.

## In plain English

In plain English: most of Sunna already looks like one system, because most screens take their colours, text, and buttons from the shared theme and components. Before this audit, the exceptions were easy to feel but hard to name: warning amber and good-news green are a different shade in almost every app, a second red is used for danger and recording, the dim behind pop-up cards is copied app by app, and the official gap and corner sizes in the design file are not the sizes screens actually use, so every author guesses nearby numbers. A few lists and tiles can also only be used with a mouse, because they were built from plain boxes instead of the shared pressable button. After the fixes below, nothing should look redesigned. The same screens should simply match each other in light mode, dark mode, every realm, and high contrast. What was tested: careful code reading only. Nothing was run and no screenshot was taken, so every overlap below is marked RISK, meaning the layout code can overlap, not that an overlap was seen on screen.

## Result at a glance

| Priority | Count | Meaning |
|---|---|---|
| High | 14 | Breaks light or dark mode, realm, contrast, or keyboard use. Fix first. |
| Medium | 18 | Visible drift of a few pixels or one state. Fix in batches. |
| Low | 10 | Cosmetic one-offs. Fix when touching the file. |
| Good patterns | 8 | Verified consistent. Listed so fixes copy them. |

Counts are after merging duplicates of the same root cause. Raw audit strings numbered about 200 across all readers. Two readers and the final merge from the first pass were lost to a quota limit, so the S to Z files and the merge were redone by direct reading for this report. Nothing in the lost work is cited here unless it was recovered and re-read.

### Fix these five first

1. **U01 — Give QML the warning and success colours.** The design file already defines a warning colour, but no screen can reach it, so apps invent five ambers and four greens.
2. **U02 — Delete the second danger red.** One hand-typed red appears 44 times beside the real theme red.
3. **U06 and U07 — Put mouse-only rows on the shared pressable button.** Whole lists in Calendar, Podcasts, Maps, the file chooser, and the Installer cannot be reached by keyboard today.
4. **U08 to U10 — Make the size scales true.** Font sizes never reach QML, the gap scale misses the most-used gap, and corner radii in the file no longer describe the shipped look.
5. **U04 — Stop copying realm colours.** The sign-in screen, its settings page, the wallpaper maker, the Installer, and Clips each carry a private copy of realm colours. They will drift the first time a realm changes.

## The baseline every finding is judged against

`tokens/tokens.json` is the single source. It defines light and dark colours (`window`, `view`, `menu_bg`, `text`, `text_secondary`, `hover`, `pressed`, `card`, and more), four realms each with tints, accent, and glow, `danger`, `caution`, per-app colours, radius (`control 7, card 10, window 14, tile 14, pill 999` at `tokens/tokens.json:24-30`), space (`xs 4, sm 6, md 10, lg 16, xl 24` at `tokens/tokens.json:31-37`), and fonts (`Inter Variable`, `JetBrains Mono`, point sizes and weights at `tokens/tokens.json:6-23`).

QML does not read that file directly. It sees `Theme.t` from `shell/huginn_shell.py:301-344`. That map exposes the colours plus `accent`, `danger`, `onAccent`, `radiusControl`, `radiusCard`, `radiusWindow`, `radiusTile`, `radiusPill`, `spaceXs` to `spaceXl`, `font`, and `fontMono`. Four gaps in that plumbing cause most findings below:

- Font sizes are never exposed, so all 2,407 `font.pixelSize` bindings are hand-typed numbers.
- `caution` is never exposed, and no success, scrim, or on-danger colour exists at all.
- Space tokens are exposed but used zero times in all 187 QML files.
- The generated `Tokens.qml` singleton from `tokens/gen_theme.py` is never imported by any QML file.

The de-facto scale that screens actually use, counted over all 187 files, is: text 11, 12, and 13; control height 30; gaps 8, 6, 10, 4, 2, 12; corner radii 10, 12, 8, 9, 16, 18. `Theme.t` is referenced 3,768 times against about 1,779 hex literals, and most hex is content. Content colours are not faults: paint palettes, photo and video content, syntax themes, chart series, game art, document paper, and user-chosen colours must stay literal. Every finding below is about window chrome (backgrounds, text, buttons, borders, selection, and states), and says so.

## How the audit was done

Eight readers split the work: app pages A to D (23 files), E to L (24), M to R (28), S to Z (63), the shell (49), a colour sweep over all 187 files, a spacing, font, and anchor sweep over all 187 files, and the shared-component baseline. Search found candidates, then every cited body was opened and read. Line numbers come from that read. The parent session spot-checked the decisive claims in the current tree, including `tokens/tokens.json:6-37`, the shared controls in `apps/qml/Toggle.qml`, `apps/qml/Seg.qml`, `apps/qml/TextBox.qml`, `apps/qml/SetRow.qml`, the settings host in `apps/qml/SettingsApp.qml`, and the S to Z counts (881 hex literals against 1,032 `Theme.t` uses; `space` token uses zero). Overlaps cannot be proved without rendering, so layout items are labelled RISK with the exact lines that would collide and when.

---

## High findings (14)

### U01 — High — Hardcoded colours — Warning and success colours do not exist for QML

- **Where:** `tokens/tokens.json` defines `caution` (light `#C46A00`, dark `#FFB340`), but `shell/huginn_shell.py:301-344` never exposes it. Invented replacements include `apps/qml/Money.qml:139-249` (`#10B981`, `#F59E0B`), `apps/qml/Monitor.qml:371-413` (`#E8A10C`, `#30A46C`), `apps/qml/Code.qml:590` and at least eleven more places (`#E3B341`), `apps/qml/GameTesting.qml:25-26` (`#34C17B`, `#E0A33A`), `apps/qml/Games.qml:82,121,283` (`#4ADE80`), `shell/qml/TopBar.qml:199` (`#3DD68C`), `shell/qml/GameBar.qml:23` (`#E0A33A`) beside `#FFB340` at `shell/qml/TopBar.qml:150` and `#F5C46B` at `shell/qml/Shell.qml:218`.
- **What could go wrong:** Green means good in four different greens and amber means careful in five different ambers. Most were chosen on dark glass, so in light mode several are pale and hard to read. High contrast cannot strengthen any of them.
- **Fix:** This needs new token plumbing (ARCHITECT, `tokens/` plus `shell/huginn_shell.py`). Expose the existing caution pair as `Theme.t.caution` and add one success pair. Then replace the literals file by file. Do not invent the names in app code first.

### U02 — High — Hardcoded colours — A second danger red is used 44 times

- **Where:** `#E5484D` at `apps/qml/Camera.qml:44-48`, `apps/qml/Recorder.qml:54`, `apps/qml/Tempo.qml:196`, `apps/qml/Writer.qml:500`, `shell/qml/Dock.qml:218`, `shell/qml/ControlCentre.qml:294`, `shell/qml/Widgets.qml:95`, and 37 more places. Playheads add two more reds: `#FF3B30` at `apps/qml/Clips.qml:1415-1417` and `#E5484D` at `apps/qml/Animate.qml:416-417`. The real token is `Theme.t.danger` (light `#D93A3F`, dark `#FF5F57`), already used 151 times.
- **What could go wrong:** Two different reds can sit side by side in one window. The pasted red never follows light mode, dark mode, or high contrast.
- **Fix:** Use `Theme.t.danger` for danger, recording, close, badge, and playhead chrome. Keep the literal only inside content palettes such as drawing swatches.

### U03 — High — Hardcoded colours — The dim behind dialogs is copied app by app

- **Where:** `#66000000` at 35 places, for example `apps/qml/Authenticator.qml:35`, `apps/qml/Writer.qml:587`, `apps/qml/Store.qml:353`; the darker `#77000000` at `apps/qml/Clips.qml:411`, `apps/qml/Code.qml:848`, `apps/qml/SettingsApp.qml:222`, `apps/qml/Tempo.qml:1271`; shell dims by five hand-picked opacities at `shell/qml/Shell.qml:798-863`. One app dims the other way: `apps/qml/Phone.qml:17-18` uses the text colour at 40 percent, which lightens in dark mode.
- **What could go wrong:** The same kind of pop-up dims by different amounts, and Reduce Transparency cannot change them together.
- **Fix:** This needs a new token (ARCHITECT, `tokens/`): one scrim colour shared by shell and apps. Then replace both literals and the Phone exception. Photo crop masks stay as content.

### U04 — High — Hardcoded colours — Realm colours are copied into five places

- **Where:** `shell/qml/GreeterView.qml:39-53` repeats all four realms dark tints, glows, and accents. The same table is copied at `apps/qml/SetSignIn.qml:20-21` and `apps/qml/SetLiveMaker.qml:11-18`. The Installer rebuilds an Aurora-dark theme at `apps/qml/Installer.qml:11-21`. Clips selection uses Aurora teal `#43D9B8` at `apps/qml/Clips.qml:264` and six more places, although the Clips app colour is purple.
- **What could go wrong:** If a realm colour changes in the design file, the desktop changes and the sign-in screen does not. Its whole purpose is to match the desktop you wake into, so the match breaks silently.
- **Fix:** Build these tables from `Theme.t` values (`tintA`, `tintB`, `accent`, `glowA`, `glowB`, `realms`). The greeter needs the colours fed through its host (ARCHITECT, `shell/`). Clips handles should use `Theme.t.accent` with alpha. Wallpaper preset colours in the maker are content and can stay.

### U05 — High — Hardcoded colours — Text on coloured buttons is hand-copied

- **Where:** `Theme.t.onAccent` already exists, but `shell/qml/TodayIslands.qml:90` and four more places spell it out as dark `#0B1512` or white, `shell/qml/AppMenuIsland.qml:81-91` always uses white on the highlighted row, and `apps/qml/SettingsApp.qml:188,193,212` plus `apps/qml/SetRow.qml:42` put `#FFFFFF` glyphs on coloured tiles.
- **What could go wrong:** White does not read on every accent. On bright dark-mode accents the correct text is near-black, which is exactly what `onAccent` computes. Hand copies stay behind when accents change.
- **Fix:** Use `Theme.t.onAccent` for text and glyphs on accent fills. Danger fills need an on-danger token (ARCHITECT, `tokens/`). Until it exists, white on today's danger red is acceptable and noted as Low at `apps/qml/Btn.qml:13-14`.

### U06 — High — Component bypass — Whole lists can only be used with a mouse

- **Where:** `apps/qml/Calendar.qml:55-93` (week lanes, events, month grid), `apps/qml/Books.qml:46-53` (covers), `apps/qml/Clock.qml:106-113` (alarm cards), `apps/qml/Contacts.qml:50-57` (A to Z jump), `apps/qml/Maps.qml:76-85` (place cards), `apps/qml/Podcasts.qml:81-83` (episode rows), `apps/qml/FileChooser.qml:122-187` (headers, rows, tiles), `apps/qml/Godot.qml:51-67` (project cards), `apps/qml/Easel.qml:458-463` (small controls), `shell/qml/ControlCentre.qml:25-38` (round buttons), `shell/qml/LivePanel.qml:89-120` (Answer and Decline), and the shared window controls at `apps/qml/GlassWindow.qml:148-196`. All are plain `Rectangle` plus `MouseArea`.
- **What could go wrong:** These look pressable but Tab cannot reach them, Space cannot press them, and a screen reader does not hear them as buttons. Sibling rows in the same window often use the shared button correctly, so keyboard users can reach some lists and not others for no visible reason.
- **Fix:** Make `Pressable` the row root. It already gives hover, press motion, focus ring, and the button role. Drag, scrub, and drawing handlers are legitimate `MouseArea` uses and are not part of this finding.

### U07 — High — Component bypass — The Installer rebuilds every control

- **Where:** `apps/qml/Installer.qml:683-697` (Back, Skip, Continue, Install) and list rows at `apps/qml/Installer.qml:155-160`, `205-211`, `239-256`, `344-353`, `392-407`, `598-615`. The file has 71 rectangles and 20 mouse areas against zero shared pressables.
- **What could go wrong:** The one program that offers help with seeing and typing from the first second has mouse-only choices for language, keyboard, Wi-Fi, disk, and time zone.
- **Fix:** Use `Btn` for the foot buttons and `Pressable` for every list row, with selected colour from `Theme.t.accent`.

### U08 — High — Spacing drift — The gap scale is unused and misses the most-used gap

- **Where:** `tokens/tokens.json:31-37` defines 4, 6, 10, 16, 24. Token uses in all 187 QML files: zero, confirmed again for S to Z in this pass. The gaps actually used are 8 (358 times), 6 (281), 10 (242), 4 (223), 2 (166), 12 (84).
- **What could go wrong:** Spacing is consistent by habit, not by design file. Nobody can tighten or loosen the whole system in one place, and a new author who follows the file literally will look wrong.
- **Fix:** This needs an ARCHITECT decision in `tokens/`: add the real steps 2, 8, and 12, or bless the de-facto scale. Do not mass-rewrite 1,700 literals in app tasks. Bind new work to the tokens once they describe reality.

### U09 — High — Font drift — Text sizes never reach QML

- **Where:** `tokens/tokens.json:10-16` defines five point sizes, but `shell/huginn_shell.py:317-322` and `tokens/gen_theme.py` expose no sizes. The de-facto scale is `Label` 13 at `apps/qml/Label.qml:3-9`, controls 12 at `apps/qml/Btn.qml:13-14`, captions 11, micro-labels 10. Inputs already disagree: `apps/qml/TextBox.qml:22-28` types at 14, `Field` at 13, `IslandField` at 12 (spot-checked in `apps/qml/TextBox.qml:20-28`).
- **What could go wrong:** The same kind of text steps size between apps, headings come in six near-identical sizes, and nothing can rescale text centrally for accessibility.
- **Fix:** This needs new token plumbing (ARCHITECT, `tokens/` plus Theme). Until then, hold the de-facto scale: 13 reading text via `Label`, 12 inside 30px controls, 11 captions, 10 micro-labels, one input size of 13.

### U10 — High — Radius drift — Corner tokens no longer describe the shipped look

- **Where:** Tokens say 7, 10, 14, 999. Screens use 1,659 literal radii against 58 token uses. Sheets alone are 16, 18, and 20 (for example `apps/qml/SettingsApp.qml:223` at 20). Even shared components are off-token: island buttons 11 at `apps/qml/Seg.qml:19`, island 16, switch 12 at `apps/qml/Toggle.qml:30`, text box 10 at height 36 at `apps/qml/TextBox.qml:20`.
- **What could go wrong:** Changing a radius token today would change almost nothing you can see. New work has no true scale to follow, so each window rounds its corners by taste.
- **Fix:** ARCHITECT first: record the real scale (controls, rows, cards, sheets, islands, panels) as tokens. Then bind shared components to them. Small nested radii of 4 to 9 and true circles at half height are geometry, not drift.

### U11 — High — Hardcoded colours — Feeds and Fonts keep private palettes

- **Where:** `apps/qml/Feeds.qml:13-16` redefines card, line, and text colours as near-misses of the tokens. `apps/qml/Fonts.qml:12-14` defines a warm paper, ink, and rule palette for the whole window.
- **What could go wrong:** High contrast rewrites the theme text colours, but it cannot reach these copies. The text you are trying hardest to read stays at old contrast.
- **Fix:** Feeds should use `Theme.t.card`, `separator`, `text`, and `text_secondary`. The Fonts proof sheet may stay warm only as a named paper token (ARCHITECT, `tokens/`). Specimen type itself is content and stays literal.

### U12 — High — Hardcoded colours — Settings tiles keep one shade for both modes

- **Where:** More than 60 tile literals across the settings pages, for example `#0A8071` at `apps/qml/SetSync.qml:53`, drawn with a white glyph by `apps/qml/SetRow.qml:41-42` (spot-checked). The settings host adds 63 hex values of its own, mostly per-page gradient pairs at `apps/qml/SettingsApp.qml:12-40`.
- **What could go wrong:** Per-page tile colours are a deliberate identity, like per-app colours. Unlike per-app colours, they have no light and dark pair, so some tiles look dull on dark cards and pale on light ones.
- **Fix:** This needs a settings-tile pair table like the per-app table (ARCHITECT, `tokens/`). Keep the identities. Give each a light and dark value, and draw glyphs with the paired on-colour.

### U13 — High — Broken theme references — Two properties that do not exist

- **Where:** `apps/qml/NotebookView.qml:14-15` falls back to `Theme.t.bg`. No `bg` key is built. `apps/qml/Tempo.qml:1364-1366` uses `Theme.t.fontUi`. Only `font` and `fontMono` exist.
- **What could go wrong:** Both fallbacks silently do nothing. The notebook can get an undefined background and over-limit export rows keep the wrong font. Nothing warns, because QML treats the missing value as empty.
- **Fix:** Use `Theme.t.view` (or `island`) and `Theme.t.font`. Add both names to the known-traps list for reviewers. No new token is needed.

### U14 — High — Component bypass — A second mouse area shadows the shared button

- **Where:** `apps/qml/Monitor.qml:271-276` and the same shape at `294-298`, `350-354`, `apps/qml/Music.qml:126-128`, and `apps/qml/Archives.qml:48-53`. A full-row `MouseArea` sits inside a `Pressable`, on top of the one `Pressable` already owns.
- **What could go wrong:** Mouse clicks take a different path from keyboard and screen-reader activation. The two paths drift apart over time, and hover state can be blocked by the area on top. Static reading cannot prove the hover failure, so that part needs a runtime check.
- **Fix:** Delete the inner `MouseArea` and use the `Pressable` click, double-click, and menu signals.

---

## Medium findings (18)

### U15 — Medium — Hardcoded colours — Security prompts hand-mix their card colour

- **Where:** `apps/qml/Pinentry.qml:22-24`, `apps/qml/PortalPrompt.qml:26-28`, `apps/qml/Authenticate.qml:25-27`. Each mixes its own light and dark card colour at radius 20.
- **What could go wrong:** Reduce Transparency and contrast settings cannot make these password prompts solid, although every other sheet using the menu colour follows them.
- **Fix:** Use `Theme.t.menu_bg` with `Theme.t.popup` where translucency is wanted, at the sheet radius from U10.

### U16 — Medium — Component bypass — Choice chips rebuild the shared segmented button

- **Where:** `apps/qml/PrintScan.qml:74-75`, `apps/qml/Reminders.qml:47-63`, `apps/qml/Calendar.qml:124-133`, `apps/qml/Games.qml:110-123`, `apps/qml/GameTesting.qml:59-64`. Each rebuilds the shared chip (`apps/qml/Seg.qml:19-25`, height 30, radius 11, spot-checked) at heights 22 to 28 and radii 7 to 9.
- **What could go wrong:** Rows of choices jump size between apps, and tooltip, checked-state, and focus fixes to the shared chip miss every copy.
- **Fix:** Use the shared chip. If a compact size is truly needed, add one size variant to the shared component (ARCHITECT, shared QML), not per-app copies.

### U17 — Medium — Component bypass — Local cards shadow the shared Card

- **Where:** `apps/qml/Monitor.qml:146` and `apps/qml/GameTesting.qml:45` each define a local `Card` at radius 16. The shared one is a pure token mapping at radius 10. `apps/qml/Money.qml:21-26` defines panels at radius 22 instead.
- **What could go wrong:** A reader cannot tell which card a line means without checking the file header. A token change moves shared cards and leaves these behind.
- **Fix:** Rename locals to `Panel` with an agreed radius from U10, or use the shared card. Never reuse a shared name for a different look.

### U18 — Medium — Component bypass — Text fields and search boxes are rebuilt six ways

- **Where:** `apps/qml/Files.qml:402-414` (including a password field), `apps/qml/Lens.qml:100-108`, `apps/qml/Help.qml:29-33`, and six shell search boxes including `shell/qml/Launcher.qml:200-259`. Heights run 30 to 56 and radii 10 to 28. The shared box at `apps/qml/TextBox.qml:20-28` already does placeholder, secret eye, focus border, and screen-reader name.
- **What could go wrong:** Every rebuild misses the next fix to the shared field. The password copy is the worst place to miss one.
- **Fix:** Use the shared text box and set size on the instance where a hero search must stay large. The shell needs one shared field of its own (ARCHITECT, `shell/qml/`).

### U19 — Medium — Hardcoded colours — Sliders redraw theme colours by hand

- **Where:** `shell/qml/ControlCentre.qml:104-109`, `apps/qml/Meter.qml:18-24` (copied at `apps/qml/Ring.qml:10` and `apps/qml/Photos.qml:200-203`), switch track and knob at `apps/qml/Toggle.qml:30,43` (spot-checked).
- **What could go wrong:** In light mode a white fill on a pale track is held together only by a hairline border. High contrast cannot strengthen any of it.
- **Fix:** Take track, fill, and thumb from existing surface and line tokens today. Name proper slider tokens when tokens next change (ARCHITECT).

### U20 — Medium — Hardcoded colours — Hover grey, editor panes, and popover cards each invent a wash

- **Where:** Fixed mid-grey hover at `apps/qml/Music.qml:126-128`, `apps/qml/Files.qml:474`, `apps/qml/DocList.qml:14-15`; private dark panes at `apps/qml/Code.qml:93-98` and `apps/qml/Clips.qml:36-38`; one-off popover cards at `apps/qml/Clips.qml:380-394`.
- **What could go wrong:** Each wash is close to a theme value but never equal, so hover reads muddier in one app and editor panes disagree by a shade. None follows contrast settings.
- **Fix:** Hover from the theme hover token, panes from the shared deep-glass values, popovers from the menu surface. Imported editor themes and syntax colours stay as content.

### U21 — Medium — Hardcoded colours — The shell overlay palette is copied into seven files

- **Where:** `#F5F7FA` alone 21 times, across `shell/qml/OverviewOverlay.qml:81-91`, `shell/qml/SnapGlass.qml:76-91`, `shell/qml/Shell.qml:173-289`, `shell/qml/TourHost.qml:190-249`, `shell/qml/CaptionBar.qml:60-97`, and more, with matching hand-mixed secondaries.
- **What could go wrong:** These always-dark scrims are internally consistent today. Any change to overlay text colour must be hunted file by file, and light-mode users get dark chrome by accident rather than by a named decision.
- **Fix:** Name overlay ink, soft, and fill once (ARCHITECT, `tokens/`), then replace the literals. Decide on record whether always-dark is the design.

### U22 — Medium — Hardcoded colours — The Office import banner mixes its own warning colours

- **Where:** `apps/qml/ImportNote.qml:10-16`, shared by Writer, Sheets, and Slides. Text colours are spelled out instead of named, and the icon uses the light warning shade in both modes.
- **What could go wrong:** The banner will not follow a text-colour or contrast change, and its icon is too dark on the dark banner.
- **Fix:** Neutral parts from theme text and surface tokens. The amber tint waits for U01.

### U23 — Medium — Font drift — Headings come in six sizes for two jobs

- **Where:** Sheet titles at 16 (`apps/qml/Files.qml:394`), 17 (many, including `apps/qml/SettingsApp.qml:229`, spot-checked), and 18. Page and empty-state titles at 19, 20, 22, 30, and 32. Small tracked section labels vary in size, weight, and letter spacing in almost every app.
- **What could go wrong:** Two windows side by side do not feel like one system, although each looks fine alone.
- **Fix:** Adopt the de-facto winners until U09 lands: sheet title 17 DemiBold, page title 30, empty title 20 to 22, one eyebrow style (11 DemiBold, wide tracking, secondary colour).

### U24 — Medium — Size drift — Control heights and page gutters wander

- **Where:** Single-line text box height 36 at `apps/qml/TextBox.qml:20` against 30 for every sibling control. Row heights spread across 22, 24, 26, 28, 30, 34. Page margins split across 10, 12, 14, 18, 20, 22 with no single gutter.
- **What could go wrong:** Form rows step up and down by a few pixels and content edges never line up between apps. The effect is small and constant, which is why it reads as roughness rather than one clear bug.
- **Fix:** Align the text box to 30, or document a two-step form scale in the shared components. Pick one page gutter and one inner gutter from U08 and apply them in shared chrome first.

### U25 — Medium — Layout RISK — Fixed widths overflow at minimum window sizes

- **Where:** `shell/qml/Launcher.qml:15` (fixed 700 by 660), `shell/qml/AppWindows.qml:14-17` (one card per window, no wrap), `shell/qml/Switcher.qml:15-25` (capped island, unclipped row), `apps/qml/Files.qml:712-733` (columns at fixed offsets), `apps/qml/Money.qml:163-164` (bar width goes negative), `apps/qml/Monitor.qml:142-144` (meter width goes negative), `apps/qml/FileChooser.qml:231-279` (bottom rows meet), `apps/qml/Music.qml:67-77` and `apps/qml/Phone.qml:99-102` (centred islands wider than the stage).
- **What could go wrong:** RISK, not seen rendered. On small screens or at larger display scale, titles clip, columns stack, and centred islands lose both ends at once.
- **Fix:** Cap widths, hide low-priority columns first, and guard computed widths so they never go negative. `shell/qml/Search.qml` and `apps/qml/PlayerBar.qml` already show the responsive pattern. Verify each at its minimum window size.

### U26 — Medium — Layout RISK — Anchors fight, tooltips spill, and popups run off screen

- **Where:** Conflicting centre anchor plus explicit `x` at `apps/qml/Photos.qml:162-163`; tooltip with no edge clamp at `apps/qml/Seg.qml:32-34` (spot-checked); formula popup with no edge clamp at `apps/qml/Sheets.qml:650-657`; export menu with no clamp in `apps/qml/ExportMenu.qml:9-16`; scroll-past and zoom painting over panels in the same Photos and notebook areas (`apps/qml/NotebookView.qml:120-126`).
- **What could go wrong:** RISK. Edge tooltips lose their ends, the formula help runs past the window near the right edge, and floating tools paint over the previous cell or the details panel.
- **Fix:** Clamp floating items inside the window, remove the losing `x`, and clip viewer areas. The context menus in Files and Easel already clamp correctly.

### U27 — Medium — Duplication — Shell and apps carry drifting copies of the same components

- **Where:** `shell/qml/Pressable.qml` springs in 100 ms while `apps/qml/Pressable.qml` uses 90 and 180 ms with overshoot, plus signals the shell copy lacks. `Label` is still identical in both trees. `Glyph` already differs by about 30 lines. The shell also has no shared field, switch, or segmented control, so Control Centre rebuilds them.
- **What could go wrong:** Buttons feel different in the shell and in apps, and every shared fix must be made twice or it lands in only one tree. Drift has already started.
- **Fix:** Sync the paired files or generate one from the other at build time (ARCHITECT, build and shell paths). Give the shell the missing basic controls built on its own pressable.

### U28 — Medium — Hardcoded colours — Session screens use raw text and one private wash

- **Where:** `apps/qml/SessionUi.qml` has 62 theme uses but 19 raw `Text` items and no `Label` (counted in this pass), plus a private track wash at `apps/qml/SessionUi.qml:151` (spot-checked). `apps/qml/Video.qml:6,77-94` keeps an always-dark stage with fixed greys for its empty state and notes.
- **What could go wrong:** Raw text misses the shared font and rendering settings, so session screens are subtly in another typeface. The video stage is content-adjacent and readable, but its empty-state words are chrome that no contrast setting can reach.
- **Fix:** Use `Label` with colour overrides where text sits on artwork. Keep the dark video stage, but take its words from named dark-theme values.

### U29 — Medium — Hardcoded colours — Document faces fall back to named fonts and single-mode ink

- **Where:** `apps/qml/SlideFace.qml:29-46` (spot-checked): white paper fallbacks, footer font fallback `"Inter"`, footer ink fallback `#555`. The same family fallback appears in Sheets canvas text. Slide, sheet, and writer canvases themselves are content and correctly literal.
- **What could go wrong:** Only the fallback plumbing drifts. If the UI font changes, footers and cell editors stay behind in the old face.
- **Fix:** Fall back to `Theme.t.font`. Leave user document fonts, sizes, and colours exactly as the document says.

### U30 — Medium — Component bypass — Checkboxes, sort headers, and pickers have no shared form

- **Where:** One-off checkboxes at `apps/qml/Disks.qml:43-56` and `apps/qml/Files.qml:479-482`; mouse-only sort headers at `apps/qml/Files.qml:716`; picker copies at `apps/qml/Games.qml:325-330` beside the shared picker used elsewhere. Settings rows themselves are consistent (`apps/qml/SetRow.qml:28-49`, spot-checked) — the drift is in what apps put inside them.
- **What could go wrong:** Each tick box is a different size and shape, sorting cannot be done from the keyboard, and picker fixes land in one copy at a time.
- **Fix:** One shared check control (ARCHITECT, shared QML), pressable sort headers, and the shared picker everywhere. Settings rows should keep hosting shared controls only.

### U31 — Medium — Font drift — Mono text, tiny readouts, and a fifth weight

- **Where:** Bare `"monospace"` at `apps/qml/Phone.qml:117-119` and `apps/qml/TempoEditor.qml:187-189` instead of the theme mono font. Permanent 9px readouts in Tempo mixer strips. `Font.Medium` (no such token weight) in the most-used chip at `apps/qml/Seg.qml:24` (spot-checked), and `Font.Black` in one hero title.
- **What could go wrong:** Pairing codes change digit shapes between machines, the smallest permanent labels sit below every caption, and emphasis weight creeps between normal and semibold.
- **Fix:** Theme mono font for codes and clocks, caption size for permanent readouts, Normal or DemiBold in the shared chip.

### U32 — Medium — Layout RISK — Top bar, spaces strip, and dock have no room negotiation

- **Where:** `shell/qml/TopBar.qml:66-70` centres the live island between a left row and a right pill with no width negotiation. `shell/qml/OverviewOverlay.qml:43-93` centres a spaces strip that grows without limit. `shell/qml/Dock.qml:12` is a content-sized row with no cap. Candidate menus in the shell lack the right-edge flip that app popovers already clamp (see U26).
- **What could go wrong:** RISK. On narrow screens the centred items lose both ends at once, which is the worst failure shape because the middle survives and the controls vanish.
- **Fix:** Clamp centred items between their neighbours, scroll or wrap growing strips, and flip menus at the right edge. Shell popovers anchored to the dock already clamp correctly and show the pattern.

---

## Low findings (10)

### U33 — Low — Window dots, privacy LEDs, and white knobs

Traffic-light dots at `apps/qml/GlassWindow.qml:148-152` and `shell/qml/Chrome.qml:92-97`, privacy LEDs at `shell/qml/TopBar.qml:150-154`, and white slider knobs are fixed convention colours. They read correctly today. The only drift is that the red dot duplicates the dark danger value in light mode, and the camera teal equals one realm's glow. Leave them, or name the trios once when tokens next change. Always pair white knobs with a theme border.

### U34 — Low — One rounder window, one squarer rail, hand pill radii

Calculator overrides the window corner to 24. The side rail uses 16 against tile 14. Several pills hand-write half-height instead of using the pill token or height over two. Each is a two-pixel dialect difference. Settle them as part of U10, not as separate churn.

### U35 — Low — Motion durations are near-misses of the tokens

Shared grow and pop animations use 240, 180, and 140 ms literals beside token values 220, 150, and 260. Reduce Motion still works, because the token gates them off. A motion retune would move hovers but not opens. Use the token durations in shared components.

### U36 — Low — Attributions, badges, and terminal wells repeat small private pairs

The map attribution pill, photo badges, and two verbatim terminal-log wells each repeat a small dark pair. All sit on content and read correctly. Define each pair once where it repeats. Standardise terminal wells only if a terminal token is ever added.

### U37 — Low — Raw text where the shared label would do

Beyond U28, a handful of raw texts remain: top-bar percentages, two mixer letters, map and device captions on artwork. Colours on artwork are justified. Missing font family is not. Use the shared label with a colour override.

### U38 — Low — Duplicate island-button components and an underused Card

One icon-button component has a single use beside 954 uses of its twin. The shared card has about 30 uses while card-shaped rectangles are hand-rolled with literal radii. Deprecate the twin and prefer the card for grouped panels (ARCHITECT, shared QML).

### U39 — Low — Fixed panel widths with no small-window fallback

A 560px AI panel, a 270px export menu, and fixed empty-state columns fit today's minimums with little spare. None breaks at current minimum sizes. Add the usual min-width cap when next editing those files.

### U40 — Low — Fragile anchor overrides on shared chips

Several close buttons cancel the chip's self-centring with an explicit undefined anchor (pattern at `apps/qml/Seg.qml:20`, spot-checked). It works today. If the chip's anchoring rule changes, those buttons can jump. A named no-centre property would be safer when the component next changes.

### U41 — Low — Greeter typeface and frost recipes drift in miniature

The sign-in face uses the fallback family instead of the variable font (see also U04), and its frosted-glass recipe is written three times at slightly different strengths. Feed the family through the host and define the frost once.

### U42 — Low — Gridlines, placeholder art, and focus outset copies

Graph gridlines paste the separator alphas, placeholder art fades to one realm's violet (`apps/qml/Music.qml:99-101`), and focus-ring outsets repeat a few negative margins. All are consistent enough today. Point gridlines at the separator, gradients at the realm glows, and leave focus outsets alone.

---

## What is already consistent (8 patterns to copy)

### G01 — Theme use at scale

`Theme.t` appears 3,768 times. Whole files such as the file chooser, Godot manager, Calculator, and AI menus contain zero hex literals. Most chrome already follows mode, realm, and per-app colour. The findings above are pockets, not the norm.

### G02 — Shared components define colour once

The pressable button, chip, field, island, card, and shell glass take hover, focus, fill, and border from the theme in one place. About nine tenths of text and buttons go through shared components (labels about 2,648 uses against about 230 raw texts).

### G03 — Content colours are correctly literal

Drawing palettes, document paper, syntax themes with proper light and dark pairs, chart series, cover art, viewfinder black, and specimen type were inspected and deliberately not counted. Do not tokenise them in any cleanup sweep.

### G04 — One layout idiom

There are zero `Layout.` attached properties and zero Layouts imports in all 187 files. Layout is anchors plus rows and columns only, so the classic anchors-versus-layout conflict cannot occur. Bars stretch their middle instead of overlapping.

### G05 — Layer order and popover clamping in the shell

Floating layers follow one readable order, dismiss scrims sit under their popups, and dock-anchored popovers clamp to screen edges. U25, U26, and U32 ask the remaining items to copy this, not invent new rules.

### G06 — Honest minimum window sizes

Dense apps raise their minimum size instead of collapsing (default 720 by 460, Tempo 1080 by 680). Fixed layouts are protected by those minimums today. Keep raising the minimum when fixed panels grow.

### G07 — Accessibility flows through the theme

Contrast, solid surfaces, and reduced motion rewrite theme values in one place (`shell/huginn_shell.py:346-369`). Every tokenised surface gets them free. That is also the concrete cost of every literal above: literals bypass the rewrite entirely.

### G08 — Typeface discipline

Family literals are almost nonexistent outside content (reading serif, emoji specimens, font previews). Weights match the token weights. Only sizes drift, which is U09, a plumbing gap rather than author carelessness.

---

## What was not checked

An item here means unknown, not consistent.

- Nothing was rendered. No app was run, no screenshot was taken, and no overlap, contrast ratio, or clipping was measured in pixels. Every layout item is a static RISK. Confirming them needs runs at minimum window sizes, at larger display scales, and in light mode, dark mode, each realm, and high contrast.
- Two large editors (Code, Clips) and parts of Sheets, Slides, and Tempo were pattern-scanned with every literal counted and read in sections, not read line by line in full. A hand-rolled control or anchor pattern that uses no literal could hide in the unscanned stretches.
- Hover stealing by stacked mouse areas (U14) depends on runtime grab order and needs a hover check by hand.
- Whether always-dark stages (video, viewfinder, device previews, shell overlays) are intended fixed semantics is a design decision. This report labels them borderline instead of assuming.
- Externally loaded live-wallpaper QML outside both folders, backend-supplied colours (device lighting palettes, network colours, per-site feed colours), and text scaling at runtime (display scale against fixed pixel sizes) were not audited.
- Animation feel, focus order beyond reachability, touch targets, and screen-reader reading order need interactive testing. This audit only proves whether a control can be reached and named.
- The first pass lost its S to Z reader, its shared-component reader, its critic, and its merge to a quota limit. Recovered readers were re-read in full for this report, S to Z was scanned directly (63 files counted, worst files and all S to Z shared components read), and no adversarial re-check was re-run. Treat single-reader S to Z judgements as one grade less certain than the double-read ranges.

## Suggested order of work

1. **Plumbing first (ARCHITECT, `tokens/` and Theme):** U01 caution and success, U03 scrim, U08 space steps, U09 font sizes, U10 radius scale, U12 tile pairs. Most app fixes cannot be written correctly until these exist.
2. **Then the mechanical swaps:** U02 danger red, U05 on-accent, U13 broken references, U20 washes. Each is a search-and-replace per app with the app smoke test as its gate.
3. **Then keyboard reach:** U06, U07, U14, U16, U18, U30. One app per task, shared components only where the task owns them.
4. **Then private palettes:** U04, U11, U15, U19, U21, U22, U27, U28.
5. **Then layout risks, verified by running:** U25, U26, U32 at minimum sizes in both modes. Static fixes without a run would repeat this audit's main limit.

Ownership note: shared QML in `apps/qml/`, everything in `shell/`, and everything in `tokens/` are ARCHITECT paths under `AGENTS.md` section 4. Worker tasks can fix literals inside one app's page and must stop and report when a fix needs the shared layer. Each batch lands with its section 8 gate: the app smoke test for app pages, the full smoke test for shared or shell work. A screenshot check in light and dark mode should accompany every colour batch, because this report could not take one.



