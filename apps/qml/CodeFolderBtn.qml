import QtQuick

// A button that shows a folder and is clicked to choose another: where Forge puts a cloned or new project.
Pressable {
    id: btn
    property string folder: ""
    property string home: ""                    // shown as ~
    readonly property string shown: home !== "" && (folder + "/").indexOf(home + "/") === 0 ? "~" + folder.slice(home.length) : folder
    name: "In " + shown + ". Choose another folder"
    width: 160; height: 30; radius: 15; border.width: 1; border.color: Theme.t.capsule_border
    color: hovered ? Theme.t.hover : Theme.t.capsule
    Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "folder"; size: 14; ink: Theme.t.text_tertiary }
    Label { anchors { left: parent.left; leftMargin: 32; right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
        elide: Text.ElideLeft; text: btn.shown; font.pixelSize: Theme.t.sizeControl }
}
