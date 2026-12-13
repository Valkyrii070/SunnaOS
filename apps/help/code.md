# Forge
Sunna's code editor: your project's files, tabs, Git, a terminal and the language tools VS Code uses.

## Open a project
Press Open Folder… (Ctrl+O) and pick the folder. Forge remembers which files you had open and opens them again next time. Recent projects are on the start page.

## Studio setup (for making games)
The first time Forge opens without a project, its start page is a checklist for a game studio's first day:
1. **Engine:** Godot (from Godot Manager) or Unreal Engine (choose its folder).
2. **Git:** your name and e-mail on commits, and Git LFS for art and sound.
3. **The project:** clone the studio's game from its Git server, make a new Godot project, or open a folder you have.
4. **Steam Deck:** pair one, optional.
5. **A frame budget:** for the main scene, optional.

Each step opens in place, and every one is optional. A clone that needs you to sign in can run in the terminal instead, where you type your token or password. A new Godot project gets a 1280×800 window (the Steam Deck's), a main scene, and Git with LFS. When all five are done, the page offers Run the Game, Run on the Deck and Run the Tests. Skip Setup brings back the usual start page. Ctrl+Shift+P › Studio Setup, or Build › Studio Setup in a game project, opens the checklist again.

## Get anywhere fast
Ctrl+P finds a file as you type part of its name. Start with > for every command, : for a line number, @ for a function or class in this file, or # for one anywhere in the project. Ctrl+Shift+P goes straight to the commands, Ctrl+T to the project's functions, classes and signals (GDScript, C#, C++, shaders and the rest; add-ons' come after your own). Letters in order are enough: pp finds _physics_process.

## Colours that mean something
Code is coloured as VS Code colours it, with VS Code's own grammars for about 75 languages, and with the grammars of extensions you add. Languages Forge didn't know before, such as Ruby, PHP, PowerShell, LaTeX and log files, open as their own language, with their own comments for Toggle Comment. A VS Code colour theme colours code with all of its own rules. Lines over 20,000 characters aren't coloured, and a long file is coloured from the top while you start reading. To go back to Forge's own, simpler colouring, turn off VS Code's grammars in Settings → Editor.
Each pair of brackets has its own colour, by how deep it is, so the one that closes a block is easy to find. Where the language's helper knows (clangd for C and C++, rust-analyzer, gopls, C#'s), names are coloured by what they are: parameters slanted, properties, types, functions and namespaces each in their own colour. Both can be turned off in Settings (Colour matching brackets, Colour names by what they are).

## Selecting more at once
Shift+Alt+Right grows the selection a step at a time: the word, the name with its dots, the string, what's in the brackets, the brackets, the call, the line, the block, everything (with a helper that knows the language's structure, its own steps). Shift+Alt+Left takes it back a step. Shift+Alt+drag (or drag with the middle button) selects a box: the same columns on each line, with a cursor on each, so you can type on all of them at once.

## Who calls this, and what's above it
Shift+Alt+H (Show Call Hierarchy) lists in the Search panel every function that calls the one under the cursor, each where its call is; open one to see who calls that, a level at a time. Calls turns it round: what this one calls. Show Type Hierarchy in the command list does the same for a class: the types below it, or (Supertypes) above. Both need a language helper that knows (clangd, rust-analyzer, gopls, C#'s).

## CodeLens
Beside each test the Tests panel knows (GUT, gdUnit4, pytest, Rust, Go, .NET, CTest) is ▶ Run Test, with a ✓ or ✗ once it has run: click it to run just that test. Where the language's helper offers more beside a line (how many references, Run with rust-analyzer) those are there too: click to list the references in the Search panel or run it. Settings › CodeLens turns them off.

## Editing helpers
Enter keeps the indent (and adds one after a colon or an opening bracket). Brackets and quotes close themselves. Tab and Shift+Tab indent and outdent the lines you've selected (with a selection inside one line, Tab puts an indent in its place). Ctrl+/ comments lines out and back in. Ctrl+= and Ctrl+- change the letter size; Alt+Z wraps long lines.

## Whole lines at a time
Alt+Up and Alt+Down move the line you're on (or the lines you've selected) up and down; with Shift they leave a copy behind. Ctrl+Shift+K deletes the line, Ctrl+J joins it to the next, Ctrl+L selects it. Ctrl+Enter starts a new line below wherever the cursor is, Ctrl+Shift+Enter one above. In Ctrl+Shift+P you'll also find Sort Lines, Remove Repeated Lines and Upper, Lower and Title Case.

## Nothing unsaved is lost
If Forge closes with changes you hadn't saved (you quit, the power went, something crashed), they're there when you open it again, still marked unsaved, and the file on disk hasn't been touched. If the file changed on disk in the meantime Forge says so, and asks before saving over it. Closing a tab and choosing not to save is the one way to let changes go.

## Find and replace
Ctrl+F finds in this file, Ctrl+H replaces. Ctrl+Shift+F searches the whole project, and can replace everywhere it found: Forge says how many places in how many files first. Open files change in their tab (Ctrl+Z takes it back); the others are saved, and what they held is in their History. Aa matches case, W whole words, .* a pattern. The page icon searches only the open files. … shows files to include and to exclude, written as VS Code writes them: levels (a folder of that name anywhere), *.gd, ./src (only at the top), *.{gd,tscn}, several separated by commas. AB beside Replace keeps each match's case (Enemy → Boss, ENEMY → BOSS). Files you've changed but not saved are searched as they are in their tabs.

In the find bar (Ctrl+F, Ctrl+H), Sel finds only in what's selected (it's on by itself when several lines are selected), and AB keeps the case when replacing. Alt+C, Alt+W, Alt+R, Alt+L and Alt+P switch match case, whole words, patterns, in-selection and preserve case. With a pattern, $1, $2… in the replacement are what its groups found. Replace All is one step for Ctrl+Z.

## Completions, problems and definitions
For Python, Forge speaks to a language server: suggestions appear as you type (Ctrl+Space asks for them), mistakes are underlined and listed under Problems, resting the pointer on a name (or Ctrl+I) shows what it is and any problem there, and F12 or Ctrl+click goes to where it's defined. Ctrl+F12 goes to its implementations (a method in each class that has one); Go to Type Definition and Go to Declaration are in the command list. When there's more than one place, they're listed in the Search panel. Other languages work the same way once their server is installed (clangd for C and C++, rust-analyzer, gopls, typescript-language-server; for C#, Languages › C# adds .NET and csharp-ls, a light helper that suits Godot .NET projects, and OmniSharp is used if that's what you have). GDScript's helper is Godot itself: the editor, when the project is open in it, or otherwise a Godot that Forge starts in the background without a window (Godot 4 projects; the first time, it imports the project, which can take a minute). Beside the highlighted suggestion is what it is and its documentation, and taking one that needs an import or an #include adds that at the top too. With **Highlight the Word Under the Cursor** on, the helper marks each use of that name (the same variable, not every word spelled alike). Without a helper, Forge still suggests words from the file and checks Python and JSON.

## Git
The branch icon on the left shows what changed. Click a file to see its changes, stage it with +, or throw the changes away. Write what changed and press Commit. With nothing staged, Forge asks before committing every change, new files included, and names them. The arrows pull and push. If the server wants a password, run the same command in the terminal once.

The coloured marks beside the line numbers show what's different from the last commit as you type: green for new lines, blue for changed ones, red where lines were removed. F7 jumps to the next change and Shift+F7 to the one before. To undo just one of them, put the cursor on it and choose Put This Change Back in Ctrl+Shift+P (Ctrl+Z brings it back).

## Big files and locks (Git LFS)
Art, sound and level files make a Git repository slow to clone. The Changes panel's Git LFS row sets up Git LFS: it suggests what to keep there for the project (an Unreal project's .uasset and .umap files, a Godot project's binary scenes, pictures, sound, models, and Easel, Flipbook and Tempo files), and which of those are lockable, since nobody can merge them. Files that are only a pointer (not downloaded yet) are counted there, with a button to download them.
A lockable file opens read-only if someone else has it locked, and the status bar says who. Otherwise starting to change it locks it for you, so nobody else changes it at the same time. Hover a changed file for Lock and Unlock; the lock button lists everyone's locks, where you can let go of yours, or break someone else's if you must. A lock can't be let go while its file has changes that aren't committed.

## Very long lines (minified files)
A file with a line over 20,000 characters, such as a minified .json or .js, opens at once with its long lines cut short and read-only. The notice above it says how long the longest line is. Format It (JSON) lays the file out a value to a line, with the project's indentation, as a change you can save or undo. Open It Whole shows all of it to edit, though each key typed in such a line can take a second. As in VS Code, lines that long aren't coloured.
Font ligatures (joined arrows and the like) are off unless you turn on Ligatures in Settings → Editor, because they make big files slower to open.

## Perforce
Many studios keep their projects in Perforce (Helix Core). Sunna doesn't include Perforce's own p4 command: install the Helix Command-Line Client from perforce.com and Forge works with any folder inside one of your Perforce workspaces. The Changes panel then shows the workspace: what you have checked out, Submit with a description, Get Latest, and a way to find files changed without Perforce being told (Reconcile).
Files stay read-only until they're checked out, as Perforce leaves them. Starting to change one checks it out; a file someone else has open exclusively says who has it. Hover a checked-out file to lock it or revert it. To check out only when you choose, turn off “Check out or lock a file when you start changing it” in Forge's settings.

## Rename and find every use
F2 renames the thing under the cursor everywhere it's used, across the project (the language server knows where; open files change but aren't saved until you save them). Shift+F12 lists every place it's used in the Search panel. Without a language server, rename changes whole words in the file and the list is found by name.

In a Godot project, scenes count too. Find All References on a script's function lists the scenes that connect a signal to it; on a signal, the connections from it; on an exported variable, the scenes that set it, including on an instance of the scene. Renaming any of them renames it in those scenes, so the connections keep working.

Rename a file or folder in the Files list, or move it with Move To… (right-click, or the Menu key or Shift+F10 on a row; the file in front also has File: Rename…, Move To… and Move to Trash in the command list), and every res:// path that names it is changed to its new place, in scenes, scripts and resources. Its .uid or .import goes with it. Paths that point at nothing (a file deleted or moved outside Forge) are listed at the bottom of the Problems panel, each a link to its line.

## Shader preview (Godot 4)
A Godot shader (.gdshader) opens with a preview beside it, drawn as you type: a 2D shader on a sprite, a 3D one on a lit sphere, a sky shader looking around. Ctrl+Shift+V shows or hides it (in a Markdown file, the same keys show how it reads). TIME runs; pause it or start it from 0 at the top.

Each uniform gets a control: a slider in its hint_range (or a range around its first value), a colour for source_color, a switch, choices for hint_enum, and a picture for a texture (Choose… has noise, a normal map, a flow map and others). Moving a control changes only the preview. The ✓ beside it makes that value the uniform's first value in your code.

A mistake is shown in the preview and in Problems, and underlined on its line; the preview keeps the last version that worked until it compiles again. Particles and fog shaders have no preview, and a 3D shader's vertex() isn't shown on the sphere.

## Scenes in Git (Godot 4)
Click a changed .tscn in the Changes panel and its changes are told in words, node by node: Body › position: Vector2(10, 20) → Vector2(12, 20), nodes added, removed, renamed or moved, connections added or gone. As text shows the lines instead. History shows a commit's scenes the same way.

When a merge leaves a scene in conflict, Settle the scene (the route icon on its row) merges it node by node. What only one side changed comes in by itself, and you choose Ours or Theirs only for what both sides changed differently. Write the Merged Scene, check it, then mark it resolved (✓). Renamed and moved nodes are followed by Godot's node ids (scenes saved by Godot 4.4 or later), so a connection to a node one side renamed still finds it.

## Run and the terminal
Ctrl+` opens a terminal under the code, in the project's folder. Ctrl+Shift+` (or + at the top of the panel) opens another, each in a tab of its own: the game's server in one, Git in another. Ctrl+PgUp and Ctrl+PgDn go between them, × closes one, and typing exit closes it too. Run (Ctrl+F5) saves everything and runs the project its usual way (make, cargo run, npm run dev, go run…) or the file in front, in the terminal in front. Set the Run command… keeps your own in a file called .huginn-run.


A project can bring commands of its own: its .huginn-run, its .vscode/tasks.json and launch.json, its .huginn-tasks.json, an extension's commands. Before one of those runs the first time, Forge shows the command whole and asks; once allowed it runs without asking until it changes. A command you set with Set the Run command… is yours already. If a file couldn't be saved (it changed on disk, or can't be written), Run, Debug, a build and the tests don't start, so what runs is always what you see.
## The running game (Godot 4)
When Forge runs a Godot 4 game (Run, Build › Run the Game, or Run as a Steam Deck), the game reports back to Forge as it would to Godot's own editor. The gauge in the rail opens the Running Game panel: the frame rate, a graph of the last few seconds of frames, and three lists.
- **Stutters**: a frame that missed the budget (Aim for 30, 60, 90, 120 or 144 fps) and took at least twice the usual time. Each one shows how long it took and the script functions that took the time. Click a function to go to it.
- **Slowest**: the functions that have taken the most time since the game started, with how often they were called and their worst frame.
- **Errors**: what the game raised (push_error, a failed check, a script error), at the line in your code where it happened, with the calls that led there. The game carries on, so you can keep playing.
Watching for stutters runs Godot's script profiler, which costs the game a little; switch it off in the panel when you don't need it. The status bar shows the game while it runs. A game started from Godot's editor reports to the editor instead.

## Change it while it runs
Save a script while the game runs from Forge and the game uses it straight away, keeping where it is and what its variables hold. A saved shader, scene or resource is loaded again in the game. While the game runs, put the cursor on a number in a GDScript or shader file and a handle appears above it: drag it left or right (Shift for ten at a time), press ◂ and ▸, or from the keyboard Ctrl+Shift+Up and Ctrl+Shift+Down (with Alt for ten at a time). The number changes in the code and in the game. A member variable's starting number (var speed := 300.0) is also set on every live object of that script, since a running game keeps what its variables hold. C# changes need the game to be run again. "Send saved changes to the game" in the panel turns this off.

## Bug reports beside the code
A bug captured in a game (Super+Alt+B, or Capture a Bug in the game bar) opens in Forge: from the notification's Open in Forge, Valhalla's Testing › Bug Reports, or the bug in Forge's rail. The report shows the clip of the last 30 seconds (or the screen), and where its logs point in your code (Godot's errors and backtraces, .NET's and Unreal's file and line), each a link to that line. You'll also see the logs with errors and warnings marked, the computer's details, and a note to write. Copy for the Issue Tracker copies it as text for a bug tracker; the .zip beside the report (Show in Files shows it) holds the clip and the full logs, to attach there.

## When the game crashes
When a game Forge runs crashes, Forge opens the file at the line that crashed. The crash and its stack are in the Bug Reports panel, the game's own functions first, each a link; Engine and System Too shows the rest. It reads Godot's crash report (the script functions that were running and Godot's words before it), a C# exception, Unreal's callstack, Rust panics, Python tracebacks, AddressSanitizer reports and Proton's backtraces.

A game you play outside Forge counts too, if it's one of your projects: run with its Godot, or built in its folder. A banner says it crashed, and Open in Forge goes to the line. For a C, C++ or Rust game built with debug information, Forge reads the crash the system kept (with gdb) to find its file and line. Each crash is kept as a crash report in Documents › Bug Reports, with what the game printed and its logs, and a .zip to send.

## Run on a Steam Deck
Build › Run on the Steam Deck sends the game to a Steam Deck on your network and runs it full screen on the Deck. The Running Game panel then shows the Deck's own frame times, stutters and errors. Saved scripts reach the game there as they do here, and a crash on the Deck opens Forge at its line. The first run sends Godot and the whole project; later runs send only what changed. Stop ends the game on the Deck.

To pair a Deck (Build › Pair a Steam Deck…):
1. On the Deck, switch to Desktop Mode (Steam button › Power).
2. Open Konsole there and type `passwd`, then `sudo systemctl enable --now sshd`.
3. In Forge, type the Deck's address (steamdeck.local, or its IP address) and choose Pair.
4. Type the Deck's password in the terminal when it asks. Forge never sees the password, and you only type it once.

If you already reach the Deck over SSH, choose "I already reach it over SSH" instead. Any Linux computer with SSH pairs the same way.

The Deck needs to be in Desktop Mode, signed in, for a run. A Godot project is run from its files with the same Godot this computer uses. Exported Linux builds and Unreal's packaged game are listed under Build too, and Windows builds run through Proton on the Deck. A C# Godot project needs an exported Linux build, since the Deck has no .NET.

## Frame budgets
A frame budget is a test that fails when a scene is too slow. With a scene open, choose Frame Budget: Add One for This Scene in Ctrl+Shift+P. That adds it to budgets.toml beside project.godot, where you set the frame rate to hold (fps), how many slow frames are allowed (slack, in percent), how long to measure (seconds) and, if you like, the most stutters, memory, draw calls or nodes allowed.

The budgets run with the other tests in the Tests panel. Each one runs its scene for a while at the Steam Deck's 1280×800, with V-Sync off, and times every frame with Godot's own profiler. When a Deck is paired and ready, the measuring happens on the Deck. Otherwise it happens on this computer, and the result says where it ran. A passed budget shows its numbers and a graph of its frames against the budget. A failed one says by how much, and which function took the time in the slow frames: click it to go to it. For a level that needs a player, make a small scene that flies a camera through it and budget that. A build machine can run the same check: `python3 /usr/share/huginn-apps/huginn_budgets.py run . --junit budgets.xml`.

## Test a Windows build in Proton
For a game, the Build menu has Test in Proton for each Windows build the project has: a Godot export preset for Windows (Export and Test in Proton when it hasn't been exported yet), an Unreal staged or packaged Windows build, or an .exe in the build folders. It runs the build through Proton, as Linux and Steam Deck players will, with Proton's log on, and at the end says how it went and what the log found (a missing DLL, a crash, graphics or Steamworks that wouldn't start). Test in Every Proton runs it for a minute in each Proton installed. The runs are listed in Valhalla › Testing › Windows Builds.

Run as a Steam Deck (in the same menu, for Godot's Run the Game, Unreal's Play, and each Windows build) runs it at the Deck's 1280×800 and 60 frames a second, in gamescope. Valhalla › Testing › Steam Deck has the other frame rates, FSR, the Deck's real size and Valve's Verified checklist.

## Ship to Steam and itch.io
In a game project, the Build panel's Ship to Steam or itch.io… opens the Ship sheet. Say where each build folder goes: an itch.io channel (windows, linux, mac or html5 tag it for that system) and a Steam depot, with the app ID and a branch to set it live on. That set-up is kept in .huginn-ship.json in the project, so your team ships the same way; the Steam account that uploads stays your own.

Neither uploader comes with Sunna OS: Get butler fetches itch.io's from itch.io, Get steamcmd fetches Valve's from Valve (or use the one in your Steamworks SDK). Sign In opens Forge's terminal for you to finish: butler in your browser, steamcmd with your password and Steam Guard code, once (Steam remembers it after that).

Give the version (Forge reads it from the project) and the patch notes (it starts them with the commits since the last release), and choose whether to tag the commit. Look Them Over checks each folder first: there, not empty, a program for its system, and nothing that shouldn't ship (debug files are left out; steam_appid.txt is flagged). Check What Would Ship asks both stores without uploading anything. Ship to itch.io, Ship to Steam and Ship Everywhere run in the Build panel and end with each build's number. Players get Steam builds from the default branch, and Valve only lets that be set live on Steamworks' site. Each release is listed at the bottom of the sheet.

## Debugging
Click beside a line number (or press F9) to put a red breakpoint there, then press F5. The program runs until it reaches one and stops; that line is marked, and the Debug panel shows the call stack (each thread's, when there are several), what every variable holds (open lists and objects a level at a time) and a console where you can work out an expression in the stopped program. F5 carries on, F10 steps over a line, F11 steps into a function, Shift+F11 steps out, Ctrl+F10 runs to the line the cursor is on, Shift+F5 stops. Breakpoints stay with the project and move with their lines as you edit.

While it's paused:
- **Rest the pointer** on a name to see what it holds (a member too: self.speed, player->hp).
- **Beside the code**, each line of the function that stopped shows what its variables hold.
- **Watch** (the Debug panel's middle column) keeps expressions you type, worked out at every stop. Right-click a variable for Add to Watch, Copy Value or Set Value… (double-click its value does the same, where the debugger can change it).
- **An exception** it stopped on is shown under its line.

**Breakpoints that do more.** Right-click beside a line number:
- **Conditional:** stops only when an expression is true (hp <= 0).
- **Hit count:** stops on that hit (5), from it (>= 5), or every so many (% 5). GDB understands a plain number only.
- **Logpoint:** prints a message instead of stopping; parts in {braces} are worked out (hp is {hp}). It's a diamond in the gutter.

A breakpoint with a condition shows a bar in its dot; one the debugger couldn't place (no code on that line, or not loaded yet) is hollow; one turned off is grey. The Breakpoints list (the left column's second tab) has them all: tick to turn one off, × to remove it, click to go to it. It also has the exceptions to stop on (debugpy: raised or uncaught; GDB: C++'s throw and catch), and + Function, which stops when a function by that name starts.

Python is debugged with debugpy. C, C++, Rust and Go use GDB, or LLDB if you choose it in Settings › Debugging (or a launch.json entry asks for it, or it's the only one installed). Build the program with debugging information (gcc -g, cargo build). Forge asks which program the first time, guesses the newest one in the build folders, and keeps it in .huginn-debug.

**C#** is debugged with netcoredbg, Samsung's open-source .NET debugger. The first time, Forge offers to fetch it from GitHub into Sunna's tools folder. F5 builds first (dotnet build, its output in the Debug console), then runs a Godot C# game with its Godot .NET, or a .NET program from its .dll. A launch.json entry of type coreclr (as Godot's own documentation writes it) works too.

**Games.** In a Godot 4 project, open it in Godot's editor, then use the command palette's "Debug: The Game in Godot" (or F5 in a script or scene): the game starts from the editor and stops at your breakpoints in GDScript. In an Unreal project, "Debug: Unreal Editor with This Project" or "Debug: The Game on Its Own (Unreal)" runs it under GDB, after building it in the Build tab.

## Side by side and the minimap
Ctrl+\ shows two files side by side (click either to type in it; picking a tab swaps them). Long files get a minimap on the right: the whole file drawn small, with the part on screen marked. Click or drag on it to go there. Turn it off with "Toggle the Minimap" in the command list (Ctrl+Shift+P).

## Who changed this line (blame)
Ctrl+Alt+B shows, by every line, who last changed it, when and why; with it on, the line you're on also shows it at its end. Click it to see that whole change.

## History
The history of the folder, or of the file you're in, with the branches drawn as lines: click a change to see what it did, file by file.

## Tests
The Tests panel finds the project's tests and runs them all, a file, or one: GUT and gdUnit4 in a Godot project (run by the project's own Godot, without a window), C#'s through dotnet test (xUnit, NUnit, MSTest, gdUnit4Net), CTest for CMake (build the project once first), pytest, Go and Rust, and a Godot project's frame budgets (below). A project with several kinds runs each in turn. Stop leaves what it hadn't finished as not run. Failures show what was expected and what came instead; click to go to the test. Ctrl+Shift+T shows the Tests panel; Run All in it runs them again.

## Back and forward
Alt+Left goes back to where you were before a jump (go to definition, a search result, a click far away) and
Alt+Right goes forward again. Ctrl+Alt+W opens the tab you closed last. Files open where you left the cursor.

## The word under the cursor, and indent guides
Every other use in view of the word the cursor is on is lightly highlighted. Faint lines run down each level of
indentation. Both can be switched off in the command list (Ctrl+Shift+P).

## A project's own rules (.editorconfig)
If the project has an .editorconfig, Forge follows it: tabs or spaces and how many, whether line ends are tidied and
a last newline added when saving, and the line endings of new files. The status bar says when one is in force.

## Ask about the project (Sunna AI)
With Sunna AI on, the sparkle in the rail (or Ctrl+Alt+I) opens a conversation about the whole project. Ask how something works, or for a change that touches several files. It looks at the files it needs first. Changes are listed one file at a time: look at each in the diff view, then Put In or Leave It. They go in as unsaved changes, and Undo takes each one back. Help › Sunna AI says more.

## Several folders in one window
"Workspace: Add a Folder…" in the command list (Ctrl+Shift+P), or right-click a folder in Files, puts another folder beside this one. The Changes panel then lists them all, with each repository's branch and how many changes it has: click one to work in it. Files shows what's changed in every one of them.

## Containers (dev containers)
If the project has a .devcontainer/devcontainer.json, "Container: Open This Project in Its Container…" starts it with Docker or Podman. Build, Run, the debugger and the terminal then work inside it, while you edit the files here as always. Before the first start, Forge lists everything the file will do on this computer: read it first, since it's the project's instructions, not yours.
- Projects that use Docker Compose start their services together; Forge works in the one the file names.
- Dev Container Features (the "features" list) are downloaded and added to the image. If one asks for more power over the container, the terminal asks you first.
- Neither Docker nor Podman comes with Sunna: Forge says which to install.
