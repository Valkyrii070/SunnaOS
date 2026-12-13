import QtQuick

// Where Tempo's export for a game puts its files: Music/Tempo Exports, until another folder is chosen in the desktop's
// own window (Picker). In a Godot or Unreal project, the folder its sound goes in is one click away.
Column {
    id: where
    property string folder: ""                  // "" is Music/Tempo Exports
    readonly property var place: Backend.gameFolder(folder)
    readonly property bool inSoundFolder: (folder + "/").indexOf(place.sound + "/") === 0
    spacing: 7

    Row {
        spacing: 10; height: 32
        Label { width: 62; anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "Folder" }
        Btn { objectName: "gameFolder"; anchors.verticalCenter: parent.verticalCenter; text: "Choose a Folder…"
            onClicked: Picker.openFolder("A folder for the game's sound", function (paths) { if (paths.length) where.folder = paths[0] }) }
        Label { objectName: "gameFolderShown"; anchors.verticalCenter: parent.verticalCenter; width: Math.min(implicitWidth, 330); elide: Text.ElideMiddle
            font.pixelSize: 12; text: "In " + (where.folder || "Music/Tempo Exports") }
        Seg { objectName: "gameFolderReset"; visible: where.folder !== ""; text: "Reset"; name: "Back to Music/Tempo Exports"; onClicked: where.folder = "" }
    }
    Label { objectName: "gameFolderNote"; visible: where.place.kind !== "" || (where.folder !== "" && !where.place.there)
        width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
        text: where.place.kind === "godot" ? "A Godot project. " + where.place.note
            : where.place.kind === "unreal" ? "An Unreal project. " + where.place.note : "That folder will be made." }
    Seg { objectName: "gameSoundFolder"; visible: where.place.kind !== "" && !where.inSoundFolder; anchors.verticalCenter: undefined
        text: "Put them in " + where.place.sound.slice(where.place.root.length + 1) + "/"; onClicked: where.folder = where.place.sound }
}
