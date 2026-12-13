#!/usr/bin/env python3
"""Forge asks for folders and files in the desktop's own windows (Picker), not in a browser or a typed path of its own.

Forge's real window and the real Picker. Only the portal is a stand-in: it keeps what was asked and gives the answer a check
wants, so closed windows, odd names and bad answers can be tried.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/code_picker_test.py .       (not as root)"""
import json
import zipfile

import picker_window as pw
from picker_window import HOME, check

GAME, TOOLS, SPACED = HOME / "game", HOME / "tools", HOME / "odd #1? "      # (a folder's name can end in a space)
ENGINE = HOME / "My Unreal "


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_files():
    put(GAME / "main.py", "print('game')\n")
    put(GAME / ".huginn-run", "touch ran-without-asking\n")
    put(TOOLS / "bake.py", "print('bake')\n")
    put(SPACED / "here.txt", "here\n")
    put(ENGINE / "Engine/Build/BatchFiles/Linux/Build.sh", "#!/bin/sh\n")
    put(HOME / "night.json", json.dumps({"name": "Night", "type": "dark", "colors": {"editor.background": "#101020", "editor.foreground": "#eeeeee"},
                                         "tokenColors": [{"scope": "comment", "settings": {"foreground": "#888888"}}]}))
    put(HOME / "shopping.txt", "milk\n")
    manifest = {"name": "owl", "publisher": "sarah", "version": "1.0.0", "contributes": {"themes": [{"label": "Owl", "path": "./owl.json"}]}}
    with zipfile.ZipFile(HOME / "owl.vsix", "w") as z:
        z.writestr("extension/package.json", json.dumps(manifest))
        z.writestr("extension/owl.json", (HOME / "night.json").read_text())


def command(w, name):
    """Runs a command of the palette. Gives what the portal was asked for it, and what the toast says."""
    return w.asks("commands.filter(function (c) { return c.name.indexOf(%s) === 0 })[0].run()" % json.dumps(name))


def choose(w, name, path, meanwhile=None):
    w.picker.will_choose(path, meanwhile)
    return command(w, name)


def folders(w):
    asked, _said = command(w, "Open Folder…")
    check("Open Folder asks the desktop's window for a folder", len(asked) == 1 and asked[0][0] == "OpenFile" and asked[0][2]["directory"].unpack(), asked)
    check("…and a closed window opens nothing and leaves nothing behind", w.backend.property("root") == "" and w.js("sheet === null"))
    choose(w, "Open Folder…", GAME)
    check("a chosen folder opens", w.backend.property("root") == str(GAME), w.backend.property("root"))

    trust = []
    w.backend.askTrust.connect(trust.append)
    w.backend.run("")
    w.spin(300)
    check("what a chosen folder wants to run is still asked about first", trust and trust[0].get("command") == "touch ran-without-asking"
          and not (GAME / "ran-without-asking").exists(), trust)
    w.backend.trustAnswer(False)
    w.js("win.sheet = null")
    check("…and choosing it trusted no language helper either", str(GAME) not in (w.backend._state.get("lsp_trust") or {}), w.backend._state.get("lsp_trust"))

    w.backend.openFile(str(GAME / "main.py"))
    w.spin()
    unsaved = "print('not saved yet')\n"
    w.backend.edit(0, unsaved)
    command(w, "Open Folder…")
    check("a closed window leaves a changed file open and changed", w.backend.property("tabs")[0]["dirty"] and w.backend._docs[0].text == unsaved)
    _asked, said = choose(w, "Open Folder…", TOOLS)
    check("another folder isn't opened over a changed file: it's said, and the changes stay", w.backend.property("root") == str(GAME)
          and "Save or close" in said and w.backend._docs[0].text == unsaved and (GAME / "main.py").read_text() == "print('game')\n", said)
    w.backend.save(0, False)
    check("…and saving writes the file it always was", (GAME / "main.py").read_text() == unsaved)

    choose(w, "Open Folder…", HOME / "gone")
    check("a folder that's gone by then opens nothing", w.backend.property("root") == str(GAME))
    choose(w, "Open Folder…", SPACED)
    check("a folder with #, ? and a space at the end of its name opens", w.backend.property("root") == str(SPACED), w.backend.property("root"))
    rows = w.js('paletteRows(">open recent")')
    check("the folders opened before are in the list of commands", [r["label"] for r in rows] == ["Open Recent: game"], rows)
    w.backend.openFolder(str(GAME))


def workspaces(w):
    _asked, said = command(w, "Workspace: Save")
    check("one folder isn't a workspace, so nowhere is asked for", not _asked and "isn't a workspace" in said, said)
    command(w, "Workspace: Add a Folder…")
    check("Add a Folder: a closed window adds nothing", len(w.backend.property("folders")) == 0)
    choose(w, "Workspace: Add a Folder…", SPACED)
    check("a chosen folder is added beside the open one", [f["path"] for f in w.backend.property("folders")] == [str(GAME), str(SPACED)], w.backend.property("folders"))
    _asked, said = choose(w, "Workspace: Add a Folder…", SPACED)
    check("the same folder again: said why not", "already" in said, said)

    space = HOME / "ours.code-workspace"
    asked, said = command(w, "Workspace: Save")
    check("saving the workspace asks the desktop's Save window, with a name ready", asked and asked[0][0] == "SaveFile"
          and asked[0][2]["current_name"].unpack() == "game.code-workspace", asked)
    check("…and a closed window writes nothing and says nothing", not list(HOME.rglob("*.code-workspace")) and said == "" and w.backend.property("workspaceFile") == "", said)
    choose(w, "Workspace: Save", HOME / "ours")
    check("a name typed without its ending gets it", space.is_file() and w.backend.property("workspaceFile") == str(space), w.js("toast.text"))
    check("…and the file names the folders", [f["path"] for f in json.loads(space.read_text())["folders"]] == ["game", "odd #1? "], space.read_text())
    _asked, said = choose(w, "Workspace: Save", HOME / "shopping.txt")
    check("a file of another kind is never written over, even when Replace was said", "ends in .code-workspace" in said
          and (HOME / "shopping.txt").read_text() == "milk\n" and not list(HOME.glob("shopping.txt.*")), said)
    _asked, said = choose(w, "Workspace: Save", HOME / "gone" / "x.code-workspace")
    check("a folder that isn't there: said, and nothing is written", said != "" and not (HOME / "gone").exists(), said)

    def changed_meanwhile():
        w.backend.removeFolder(str(SPACED))
        w.backend.addFolder(str(TOOLS))
    before = space.read_bytes()
    _asked, said = choose(w, "Workspace: Save", space, changed_meanwhile)
    check("another workspace by the time of the answer isn't written over the first one's file", "nothing was saved" in said and space.read_bytes() == before, said)


def files(w):
    asked, _said = command(w, "Colour Theme: Import")
    check("a theme is chosen in the desktop's window, and a closed one changes nothing", asked and asked[0][0] == "OpenFile" and not w.backend._theme, asked)
    _asked, said = choose(w, "Colour Theme: Import", HOME / "shopping.txt")
    check("a file that isn't a theme: said why", "theme" in said and not w.backend._theme, said)
    choose(w, "Colour Theme: Import", HOME / "night.json")
    check("a chosen theme is in use", w.backend._theme.get("name") == "Night", w.backend._theme.get("name"))

    _asked, said = choose(w, "Build: Choose Unreal", TOOLS)
    check("a folder that isn't Unreal Engine: said why", "isn't an Unreal Engine" in said, said)
    choose(w, "Build: Choose Unreal", ENGINE)
    check("Unreal Engine's folder is kept as it was chosen, the space at its end too", w.backend.property("build")._cfg.get("unreal") == str(ENGINE),
          w.backend.property("build")._cfg)

    command(w, "Extensions…")
    w.picker.will_choose(HOME / "owl.vsix")
    w.click("extFromFile")
    w.spin(900)
    check("an extension's file is chosen in the desktop's window and installed", any(e["id"] == "sarah.owl" for e in w.backend.property("extensions")),
          w.js("toast.text"))
    w.js("win.sheet = null")

    w.js("studioOpen = true")
    w.backend.property("studio").pick("project")
    w.js('studioTab = "clone"')
    w.spin(300)
    w.click("cloneInto")
    w.spin()
    check("where a clone goes stays as it was when the window is closed", w.find("cloneInto").property("shown") == "~/Games")
    w.picker.will_choose(HOME / "Projects ")
    w.click("cloneInto")
    w.spin()
    check("…and is the folder chosen, the space at its end too", w.find("cloneInto").property("folder") == str(HOME / "Projects ")
          and w.find("cloneInto").property("shown") == "~/Projects ", w.find("cloneInto").property("folder"))
    w.js('studioTab = "new"')
    w.spin()
    check("a new project goes there too", w.find("newInto").property("folder") == str(HOME / "Projects "))
    w.js("studioOpen = false")

    command(w, "Remote: Open a Folder")
    check("a folder on another computer is still typed: the desktop's window can't see it", w.js("sheet.kind") == "remote" and w.find("nameBox").isVisible())
    w.js("win.sheet = null")


def demo(w):
    def written():
        return {path: path.read_bytes() for path in HOME.rglob("*.code-workspace")}
    w.backend.openFolder(str(GAME))
    w.backend.addFolder(str(TOOLS))
    before = written()
    asked, said = command(w, "Workspace: Save")
    check("the demo saves nothing and says so", len(w.backend.property("folders")) > 1 and not asked and "demo" in said and written() == before, said)


def outside():
    import huginn_code
    check("Forge's own folder browser is gone", not hasattr(huginn_code.Code, "browse") and "browseAt" not in (pw.ROOT / "apps/qml/Code.qml").read_text())


pw.run("code", make_files, [folders, workspaces, files], [demo], outside)
