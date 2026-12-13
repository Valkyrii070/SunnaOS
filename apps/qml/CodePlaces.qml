import QtQuick

// Where Forge asks for a folder or a file: always the desktop's own Open and Save windows (Picker), never one of its own.
// A closed window gives nothing, and then nothing happens here either. Folders on another computer aren't asked for here:
// the desktop's window can't see them, so they are typed as user@computer:/folder (Remote: Open a Folder on Another Computer).
QtObject {
    id: places
    signal said(string words, bool bad)         // something to tell the person
    signal unrealChosen()                       // Unreal Engine's folder is known now

    readonly property string workspaceEnding: ".code-workspace"

    function tell(problem) { if (problem) places.said(problem, true) }

    // Backend.openFolder says itself why a folder can't be opened: unsaved files in the open one, say
    function openFolder() {
        Picker.openFolder("Open a folder", function (paths) { if (paths.length) Backend.openFolder(paths[0]) })
    }
    function addFolder() {
        Picker.openFolder("Add a folder to the workspace", function (paths) { if (paths.length) places.tell(Backend.addFolder(paths[0])) })
    }
    function chooseUnreal() {
        Picker.openFolder("Where is Unreal Engine? The folder that holds Engine and Setup.sh", function (paths) {
            if (!paths.length) return
            var problem = Backend.build.setUnreal(paths[0])
            if (problem) places.tell(problem)
            else places.unrealChosen()
        })
    }
    // Where a cloned or new project goes: then(folder) is called only when one was chosen
    function chooseProjectsFolder(then) {
        Picker.openFolder("Where the project's folder goes", function (paths) { if (paths.length) then(paths[0]) })
    }

    function importTheme() {
        Picker.open("Choose a VS Code colour theme", [["VS Code colour themes", "*.json *.jsonc"]], function (paths) {
            if (paths.length) places.tell(Backend.importTheme(paths[0]))
        })
    }
    function installExtension() {
        Picker.open("Install an extension from a file", [["VS Code extensions", "*.vsix *.VSIX"]], function (paths) {
            if (paths.length) Backend.installExtensionInBackground(paths[0])
        })
    }

    function workspaceFolders() { return Backend.folders.map(function (folder) { return folder.path }).join("\n") }
    function saveWorkspace() {
        if (!Backend.folders.length) { places.tell("One folder isn't a workspace: add another first."); return }
        var asked = workspaceFolders()
        var name = (Backend.workspaceFile || Backend.folders[0].path + workspaceEnding).split("/").pop()
        Picker.save("Save the workspace as a file", name, [["VS Code workspace", "*" + workspaceEnding]], function (path, problem) {
            if (!path) { places.tell(problem); return }
            // Forge can still be used while the Save window is open. The file that was named, and perhaps agreed to be
            // replaced, was for the workspace of that moment, so another one isn't written over it.
            if (workspaceFolders() !== asked) { places.tell("The workspace changed while you chose a place, so nothing was saved."); return }
            problem = Backend.saveWorkspace(path)
            if (problem) places.tell(problem)
            else places.said("The workspace was written to " + Backend.workspaceFile + ".", false)
        })
    }
}
