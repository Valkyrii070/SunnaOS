# Valhalla
All your games in one place: Steam, Epic, GOG, Amazon and your own.

## Where games come from
Games you install with Steam appear by themselves, Windows games included. Epic, GOG and Amazon games appear once they're installed with Heroic, a free launcher for those three shops (you sign in to those accounts inside Heroic).

## Add your own
Press Add a Game and pick the game's program (a Windows .exe or a Linux game), or drop it onto the window. Each Windows game gets its own bottle for saves and settings.

## Play
Pick a game in the carousel and press Play. Stop ends it.

## A profile per game
Choose the compatibility layer, launch arguments, environment variables, the performance overlay, GameMode and which copy of a Windows file wins. Every game, Steam's too, also has a frame-rate cap (keeps the card cooler and quieter), FSR upscaling (draws the game smaller and sharpens it up, for more frames) and GameMode, used every time it starts however you start it. For a Steam game you also pick its Proton version here; Sunna writes it into Steam's settings when Steam is closed, so it takes effect the next time Steam starts.

## Proton-GE
Proton-GE is a build of Proton with fixes for games that don't start or play badly with Steam's own. Press Proton-GE at the top, then Install. Restart Steam and choose it for a game in its Properties › Compatibility. Update and Remove are in the same place.

## Game Mode
Game Mode is Steam's big-screen interface on its own, as on a Steam Deck or SteamOS: made for a controller and a TV. Choose Game Mode in Valhalla or in the start menu's bottom row, or pick Sunna OS Game Mode on the sign-in screen. It fills your main screen and the others go dark. To come back, choose Power › Switch to Desktop in Steam. Steam needs to be installed and signed in once on the desktop first. On an HDR screen, turn HDR on in Steam's Settings › Display; the frame rate and other stats are in Steam's quick menu › Performance.

## While you play
Press Super+G for the game bar: frames per second and the frame times of the last moments, the graphics card and processor, Do Not Disturb, your microphone, the volume and a screenshot. Press Super+G again to close it. Super+Alt+G keeps the stats in the screen's corner, with a small frame-time graph and the 1% low. The screen doesn't dim or lock while a game fills it, even if you only use a controller.

## Testing a game
For making a game as much as playing one. Testing, at the top of Valhalla, keeps what these tools make. They show automatically once you make games here (Godot from Godot Manager or opened once, Unreal in Forge, a game project in Forge), and stay out of the way for players who don't: Settings › Desktop › Game testing tools turns them on or off for good.

- **Test runs.** While a game plays, press Super+Alt+R (or Record a Test Run in the game bar), play the part you want to measure, and press it again. Every frame's time is kept, with the graphics card's and processor's readings, in Documents › Game Tests. Testing › Test Runs shows the average frame rate, the 1% and 0.1% lows, the usual and the longest frame, and the hitches (frames that took more than twice as long as the usual one), with the frame times over the whole run. Compare With… puts one run against another: before and after a change, or two computers. Runs are in MangoHud's columns, and MangoHud's own logs open here too (Open a Log…). A run stops by itself when the game closes.
- **Bug reports.** When something goes wrong, press Super+Alt+B (or Capture a Bug in the game bar). A folder in Documents › Bug Reports gets a picture of the game's screen, its frame times over the last half minute, the logs it wrote since it started (Godot's, Unreal's, Unity's, Proton's), and this computer's details, with a .zip beside it to attach to the report. Your name, user name, computer's name and network names are replaced in it, as in a problem report. Write what happened under What went wrong; the note goes in the .zip. When the game was run from its project, Open in Forge (in the notification, and in Testing › Bug Reports) shows the report beside the game's code, with each place its logs point at a link to that line.
- **Crashes.** When a game from one of your projects crashes, even outside Forge, a crash report is made for it by itself. It goes in the same Bug Reports folder, marked as a crash, with where it crashed. Open in Forge goes straight to the line that crashed.
- **The last 30 seconds.** Turn on Keep the Last 30 Seconds in the game bar, and each bug report also has a clip of what led up to it, as an MP4 that plays in any bug tracker. It records the screen into memory all the while, with the graphics card's own video encoder when it has one (with Ubuntu's media formats, chosen at installation), which costs the game a little, so it's off until you turn it on, and it turns off when you sign out. The corner of the screen says so while it's on; with more than one screen it asks which one.
- **Windows builds.** Most Linux and Steam Deck players run the Windows build of a game through Proton. Testing › Windows Builds runs your .exe the same way: choose a Proton, whether to start from a fresh prefix (an empty Windows, like a first-time player) and whether to close it after a minute (it passes if it's still running). Test in Every Proton does a short run in each one installed. Each run keeps Proton's log and the game's output, and says what went wrong in plain words: a missing DLL and where it comes from, a crash, graphics that wouldn't start, Steamworks or anti-cheat. Forge's Build menu has Test in Proton for a Godot or Unreal project's Windows build.
- **Steam Deck.** Testing › Steam Deck runs a build (Windows through Proton, or Linux) the way a Deck shows it: at 1280×800, at the Deck's frame rates (60, 40 or 30 on the LCD model; 90, 60, 45 or 30 on the OLED), optionally drawn at 960×600 and scaled up with FSR, and at the Deck's real size on your monitor, so you see how big text really is in the hand. A picture of it shows whether it fills the screen, beside 9- and 12-pixel guides for text. Valve's Deck Verified checklist is kept for each build: input, display, seamlessness, system support and performance. Some answers are worked out for you (whether it ran in Proton, anti-cheat, whether it fits the screen), the rest are yours, and it says what they'd come to: Verified, Playable or Unsupported. Copy the Checklist gives it as Markdown for your team. It can't tell you how fast the game runs on a Deck; check that on one.

## Take Off the Shelf
Removes a game from this list only. Its files and saves stay.

## Game Mode
Game Mode (in the app list, and under Power in the launcher) fills your main screen with Steam's big-screen interface, the one on the Steam Deck: made for a controller and a TV. Steam is part of Sunna OS: open it once on the desktop first, so it can fetch the rest of itself and you can sign in. To come back to the desktop, choose Power › Switch to Desktop in Steam.

## Decky Loader
In the Game Mode app, Add Decky Loader puts in the Steam Deck community's plugin loader: plugins for themes, sound, battery and frame rates, in Steam's quick menu (the ••• button). It's downloaded from its makers' latest release and checked before it's kept, starts only with Game Mode, and runs as you, so the few plugins that need the whole system don't work. Turn it off or remove it there; its plugins are kept for if it comes back.
