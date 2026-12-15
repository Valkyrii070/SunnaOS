# Forge acceptance bar

The human's bar of 2026-12-15, for Forge as a Godot IDE. Forge is done when this is true:

"Forge acceptance bar (Godot IDE): my partner can open a real studio Godot project, edit GDScript with working completion, diagnostics, hover, go-to-definition, set and hit breakpoints, inspect variables and call stack, run a scene, run the project, attach the debugger, use Git, use the terminal, and manage Godot versions — for a full workday without opening VS Code."

"Multi-cursor (add cursor, select next occurrence, apply edits across cursors) and code folding (fold/unfold functions and blocks, fold markers in the gutter) must work in the GTK frontend."

Multi-cursor and folding are part of the bar, not extras: the partner uses them every day.

## Decisions (the human, 2026-12-15)

These answer the open questions in `docs/forge_core_audit.md`.

- **Frontend.** The QML frontend is frozen. GTK is the only active Forge frontend; QML Forge isn't shipped actively.
- **"Attach the debugger"** means attaching to a running Godot game process. The work is the attach workflow: find the process, connect over DAP, breakpoints, stepping, watch and call stack against it, and disconnect. Godot ships the debug adapter and Forge already has a DAP client (`apps/huginn_debug.py`), so no debugger is written from scratch.
- **Shipping.** A `.deb` first (Ubuntu base), an AppImage as the fallback for other distributions. Not Flatpak first: a sandbox fights the host tools Forge drives (Godot, Git, language servers, debug adapters, the shell). Flatpak may come later for Clips, Easel, Tempo or the browser.
- **Editor surface.** Not chosen yet. It waits for the Godot reality check (`docs/forge_godot_reality_check.md`). Then three paths are weighed with a fresh estimate: GtkSourceView 5 with multi-cursor and folding added; a GTK window with WebKitGTK and CodeMirror 6 for the text; or an editor of our own (for completeness, not recommended).
- **Order.** Nothing else starts until the reality check is back and reviewed: no core split, GTK frontend, editor, attach work or packaging.
