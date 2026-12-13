import QtQuick

// Hover tint + press: it gives a little as you press (90 ms) and springs back as you let go (Huginn's motion).
// For the keyboard and the screen reader too: Tab reaches it (a ring shows round it), Return or Space presses it, and
// to Orca it's a button named by the words inside it, or by `name` when it's only an icon.
Rectangle {
    id: root
    signal clicked()
    signal doubleClicked()
    property bool active: false
    property string name: ""                 // what the screen reader calls it when the words inside don't say (an icon)
    property alias hovered: area.containsMouse
    property alias cursorShape: area.cursorShape
    property bool rightClick: false          // a right click asks for its menu (menuAsked) too, not only the keyboard
    property point menuAt                    // where that menu was asked for: the pointer, or its middle from the keyboard
    property int modifiers: 0                // Ctrl, Shift… held for the click or the key that pressed it
    color: active ? Theme.t.accent : (area.containsMouse ? Theme.t.hover : "transparent")
    radius: Theme.t.radiusCard
    scale: area.pressed ? Theme.t.pressScale : 1
    Behavior on scale { NumberAnimation { duration: area.pressed ? 90 : 180; easing.type: area.pressed ? Easing.OutQuad : Easing.OutBack; easing.overshoot: 2.2 } }
    Behavior on color { ColorAnimation { duration: Theme.t.hoverMs } }
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: name !== "" ? name : wordsIn(root, 0)
    Accessible.focusable: true
    Accessible.onPressAction: { root.modifiers = 0; root.clicked() }
    signal menuAsked()                                   // the Menu key, or Shift+F10: what a right click would open
    Keys.onPressed: function (e) {
        root.modifiers = e.modifiers
        if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { root.clicked(); e.accepted = true }
        else if (e.key === Qt.Key_Menu || (e.key === Qt.Key_F10 && (e.modifiers & Qt.ShiftModifier))) { root.menuAt = Qt.point(width / 2, height / 2); root.menuAsked(); e.accepted = true }
    }
    // the first words inside it, as a person reads it (a hidden label, or one in a tooltip it hasn't shown, doesn't
    // count); with no words, what its icon means (a button that's only an × is Close)
    function wordsIn(item, depth) {
        var icon = ""
        for (var i = 0; i < item.children.length && depth < 5; i++) {
            var c = item.children[i]
            if (!c.visible) continue
            if (typeof c.text === "string" && c.text !== "" && c.readOnly === undefined) return c.text
            if (!icon && c.ink !== undefined && typeof c.name === "string" && c.name !== "") icon = c.name
            var deeper = wordsIn(c, depth + 1)
            if (deeper !== "" && deeper.indexOf("icon:") !== 0) return deeper
            if (!icon && deeper !== "") icon = deeper.slice(5)
        }
        return depth > 0 ? (icon ? "icon:" + icon : "") : iconWords(icon)
    }
    readonly property var icons: ({ "x": "Close", "close": "Close", "plus": "Add", "minus": "Remove", "trash": "Delete", "edit": "Edit", "pencil": "Edit",
        "play": "Play", "pause": "Pause", "stop": "Stop", "record": "Record", "next": "Next", "prev": "Previous", "previous": "Previous", "skip": "Skip",
        "back": "Back", "forward": "Forward", "up": "Move Up", "down": "Move Down", "left": "Left", "right": "Right", "chevron": "More", "more": "More",
        "menu": "Menu", "gear": "Settings", "settings": "Settings", "search": "Search", "find": "Find", "folder": "Choose a Folder", "open": "Open",
        "save": "Save", "share": "Share", "copy": "Copy", "paste": "Paste", "cut": "Cut", "undo": "Undo", "redo": "Redo", "refresh": "Refresh",
        "history": "History", "info": "Information", "help": "Help", "lock": "Lock", "unlock": "Unlock", "eye": "Show or Hide", "volume": "Sound",
        "mute": "Mute", "mic": "Microphone", "camera": "Camera", "route": "Directions", "pin": "Pin", "star": "Favourite", "heart": "Like",
        "download": "Download", "upload": "Upload", "send": "Send", "attach": "Attach", "link": "Link", "filter": "Filter", "sort": "Sort",
        "list": "List", "grid": "Grid", "zoomin": "Zoom In", "zoomout": "Zoom Out", "fullscreen": "Full Screen", "expand": "Expand", "collapse": "Collapse",
        "wifi": "Wi-Fi", "bluetooth": "Bluetooth", "sun": "Brightness", "moon": "Dark", "shield": "Privacy", "bell": "Notifications", "calendar": "Calendar",
        "clock": "Time", "check": "Done", "okcircle": "Done", "bug": "Testing", "gamepad": "Game", "window": "Window", "doc": "Document", "image": "Picture" })
    function iconWords(n) {
        if (!n) return ""
        if (icons[n]) return icons[n]
        var w = n.replace(/[-_]+/g, " ")
        return w.charAt(0).toUpperCase() + w.slice(1)
    }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true
        acceptedButtons: root.rightClick ? Qt.LeftButton | Qt.RightButton : Qt.LeftButton
        onClicked: function (m) {
            root.modifiers = m.modifiers
            if (m.button === Qt.RightButton) { root.menuAt = Qt.point(m.x, m.y); root.menuAsked() } else root.clicked() }
        onDoubleClicked: function (m) { root.modifiers = m.modifiers; if (m.button === Qt.LeftButton) root.doubleClicked() } }
    Rectangle {   // reached from the keyboard
        visible: root.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: root.radius + 3; color: "transparent"
        border.width: 2; border.color: Theme.t.accent; z: 99
    }
}
