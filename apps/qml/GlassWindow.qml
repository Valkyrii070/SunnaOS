import QtQuick
import QtQuick.Window
import QtQuick.Shapes

// The frame of a glass-and-islands app: no title bar, a rounded window tinted with the app's colour, light in that
// colour coming from where the app's main island sits, and controls floating in islands above the content.
Window {
    id: win
    property string glow: "bottom"            // where the light comes from: bottom, top, left, right, centre or none
    property real glowBoost: 1                // an app can turn its light up (Code's glass panels): a factor on the theme's
    property real glowX: 0.5                  // for "centre": the light's place, as fractions of the window
    property real glowY: 0.42
    property color baseColor: Theme.t.appBase  // the window's own colour (Terminal is darker than its tint)
    property int padTop: 0                    // room kept clear of the islands, for content that fills the window
    property int padBottom: 0
    property int padLeft: 0
    property int padRight: 0
    property real corner: Theme.t.radiusWindow
    property bool bare: false                 // true: nothing floats and nothing is kept clear (a slide show, a film)
    // The older way to say the same things, kept so an app can list its side column and its buttons simply:
    property int sidebarWidth: 0              // above 0: `sidebar` shows as a rail down the left
    property alias sidebar: sideRail.items
    property alias toolbar: toolIsland.items  // shows as the island at the top right, first item rightmost
    property string keptRow: ""               // the list row the keyboard was last on, so a list made again can put it back (PressRow)
    function backToRow() {                    // after a menu or a sheet that was opened from that row
        var row = keptRow !== "" ? rowNamed(body, keptRow) : null
        if (row) row.forceActiveFocus(Qt.TabFocusReason)
    }
    function rowNamed(item, key) {
        for (var i = 0; i < item.children.length; i++) {
            var c = item.children[i]
            if (!c.visible) continue
            if (c.pressRow === true && c.rowKey === key) return c
            var inside = rowNamed(c, key)
            if (inside) return inside
        }
        return null
    }
    property string heading: ""               // shown beside the app's name
    default property alias content: body.data
    property alias islands: over.data         // the floating layer: Island items, anchored to the window
    property bool maximised: visibility === Window.Maximized
    // Something is being typed into (a text field or box has the keyboard): single keys, and editing keys like Ctrl+Z,
    // Ctrl+A and Space, belong to it then, not to the app's shortcuts.
    readonly property bool typingText: activeFocusItem !== null && activeFocusItem.cursorPosition !== undefined && activeFocusItem.readOnly !== true
    // Filled, under the island top bar (Huginn's own compositor): the window reaches up behind the bar, and its top
    // islands sit in the bar's row, beside the shell's. Where those end: AppMenu.bar (the shell keeps it).
    readonly property var barInfo: typeof AppMenu !== "undefined" && AppMenu !== null && AppMenu.bar ? AppMenu.bar : ({})
    readonly property bool lifted: maximised && (barInfo.h || 0) > 0 && (barInfo.screens || []).indexOf(Screen.name) >= 0
    readonly property int barIh: lifted ? Math.max(32, Math.min(40, barInfo.ih || 34)) : 40   // the top islands, as tall as the bar's
    readonly property real topY: lifted ? Math.max(0, (barInfo.h - barIh) / 2) : 12            // where the top islands sit
    readonly property real liftLeft: lifted ? (barInfo.left || 0) + 8 : 12              // and how far in, each side
    readonly property real liftRight: lifted ? (barInfo.right || 0) + 8 : 12
    readonly property real r: maximised || visibility === Window.FullScreen ? 0.01 : corner
    // Help borrows the colour of the app it is talking about. (The app's own colour, not the accent: while colour is
    // judged the accent turns grey, and the light fades out in the app's colour rather than jumping to grey.)
    property color tintColor: Theme.t.appColour || Theme.t.accent
    property real glowPeak: Math.min(0.75, Theme.t.glowStrength * glowBoost)
    // Judging colour (Theme.setJudging: Easel's Curves and proofing, Clips' grading): the tint, the light and the
    // islands fade to neutral, and back, over a quarter of a second
    Behavior on glowPeak { NumberAnimation { duration: Theme.t.still ? 0 : 250; easing.type: Easing.InOutQuad } }
    Behavior on baseColor { ColorAnimation { duration: Theme.t.still ? 0 : 250; easing.type: Easing.InOutQuad } }
    Behavior on islandColor { ColorAnimation { duration: Theme.t.still ? 0 : 250; easing.type: Easing.InOutQuad } }
    // The name island's colour: an app whose panels are its own glass (Code) gives it the same; in the top bar's row
    // (filled, under Huginn's own compositor) it stays the bar's, beside the shell's islands
    property color islandColor: Theme.t.island
    property color islandLineColor: Theme.t.islandLine
    // ---- the app's own glass, for its panels (Code, Clips, Tempo): the window's tint and light come through it, and
    // `deepGlass` is a darker pane of it under dense work (code, a timeline). Reduce Transparency makes them solid.
    readonly property bool clearGlass: !Theme.t.solid
    readonly property color glass: !clearGlass ? Theme.t.island : Theme.t.dark ? Qt.rgba(1, 1, 1, 0.065) : Qt.rgba(1, 1, 1, 0.55)
    readonly property color glassLine: Theme.t.contrast || !clearGlass ? Theme.t.islandLine : Theme.t.dark ? Qt.rgba(1, 1, 1, 0.1) : Qt.rgba(0.08, 0.12, 0.16, 0.13)
    readonly property color glassHover: Qt.tint(glass, Theme.t.hover)
    property color deepGlass: !clearGlass ? (Theme.t.dark ? "#111318" : "#FCFCFE") : Theme.t.dark ? Qt.rgba(0.03, 0.035, 0.05, 0.74) : Qt.rgba(1, 1, 1, 0.84)
    readonly property color topGlass: lifted ? Theme.t.island : glass       // top islands: in the top bar's row, the bar's own
    readonly property color topGlassLine: lifted ? Theme.t.islandLine : glassLine
    // Where something `w` wide sits to be in the middle (a start screen's picture and button), in the window's own
    // coordinates: the middle of the whole window, unless that would run into the island down the left (`rail`, or the
    // sidebar); then the middle of the room beside it. `top` and `h`: where it is up and down, for whether they meet.
    function middleX(w, top, h, rail) {
        var r = rail || sideRail, mid = (width - w) / 2
        if (!r || !r.visible || r.width <= 0 || r.height <= 0) return mid
        var right = r.x + r.width + 20
        if (mid >= right || top > r.y + r.height + 16 || top + h < r.y - 16) return mid
        return right + Math.max(0, (width - right - w) / 2)
    }
    width: 1100; height: 720; minimumWidth: 720; minimumHeight: 460
    visible: true; color: "transparent"
    flags: Qt.Window | Qt.FramelessWindowHint

    Rectangle { anchors.fill: parent; radius: win.r; color: win.baseColor }
    Shape {   // the glow: one gradient painted in the window's own rounded outline (no blur, so it costs nothing)
        anchors.fill: parent; visible: win.glow !== "none"
        ShapePath {
            strokeWidth: 0; strokeColor: "transparent"
            fillGradient: RadialGradient {
                centerX: win.glow === "left" ? -win.width * 0.05 : win.glow === "right" ? win.width * 1.05 : win.glow === "centre" ? win.width * win.glowX : win.width / 2
                centerY: win.glow === "bottom" ? win.height * 1.1 : win.glow === "top" ? -win.height * 0.1 : win.glow === "centre" ? win.height * win.glowY : win.height / 2
                focalX: centerX; focalY: centerY; focalRadius: 0
                centerRadius: win.glow === "left" || win.glow === "right" ? win.height * 0.85 : win.glow === "centre" ? win.height * 0.62 : Math.max(win.width * 0.48, win.height * 0.8)
                GradientStop { position: 0; color: Qt.rgba(win.tintColor.r, win.tintColor.g, win.tintColor.b, win.glowPeak) }
                GradientStop { position: 0.55; color: Qt.rgba(win.tintColor.r, win.tintColor.g, win.tintColor.b, win.glowPeak * 0.28) }
                GradientStop { position: 1; color: Qt.rgba(win.tintColor.r, win.tintColor.g, win.tintColor.b, 0) }
            }
            startX: win.r; startY: 0
            PathLine { x: win.width - win.r; y: 0 } PathArc { x: win.width; y: win.r; radiusX: win.r; radiusY: win.r }
            PathLine { x: win.width; y: win.height - win.r } PathArc { x: win.width - win.r; y: win.height; radiusX: win.r; radiusY: win.r }
            PathLine { x: win.r; y: win.height } PathArc { x: 0; y: win.height - win.r; radiusX: win.r; radiusY: win.r }
            PathLine { x: 0; y: win.r } PathArc { x: win.r; y: 0; radiusX: win.r; radiusY: win.r }
        }
    }
    // A light grain over the glow: a soft gradient in so few shades shows rings, and grain breaks them up.
    Image { anchors { fill: parent; margins: 5 } source: "grain.png"; fillMode: Image.Tile; smooth: false; visible: win.glow !== "none" }
    Rectangle { anchors.fill: parent; radius: win.r; color: "transparent"; border.width: 1; border.color: Theme.t.islandLine }
    // With no title bar, any empty part of the window moves it; double-click the top strip to maximise.
    MouseArea {
        anchors.fill: parent
        onPressed: win.startSystemMove()
        onDoubleClicked: function (m) { if (m.y < 64) win.maximised ? win.showNormal() : win.showMaximized() }
    }
    // A file dragged in (from the desktop, Files or the dock) opens here, in the apps that open files: those set
    // dropOpens, and open it with openDropped(paths) when they have one, else their backend's openFile or open. An
    // app's own drop places (a playlist, an attachment) sit over this one and keep their files.
    property bool dropOpens: false
    property var openDropped: null
    property var dropPaths: []                          // what's being dragged over the window, for dropLabel
    property string dropLabel: ""                       // what dropping does, when it isn't opening the file
    function localPaths(urls) {
        return (urls || []).map(function (u) { var t = u.toString(); return t.indexOf("file://") === 0 ? decodeURIComponent(t.slice(7)) : "" })
                           .filter(function (p) { return p.charAt(0) === "/" })
    }
    DropArea { id: fileDrop; anchors.fill: parent; z: -1; enabled: win.dropOpens && !win.bare; keys: ["text/uri-list"]
        onEntered: function (d) { win.dropPaths = win.localPaths(d.urls) }
        onExited: win.dropPaths = []
        onDropped: function (d) {
            var paths = win.localPaths(d.urls)
            win.dropPaths = []
            if (!paths.length) return
            if (typeof win.openDropped === "function") win.openDropped(paths)
            else if (typeof Backend.openFile === "function") Backend.openFile(paths[0])
            else if (typeof Backend.open === "function") Backend.open(paths[0])
            d.accept(Qt.CopyAction)
            win.requestActivate()
        } }
    Rectangle { visible: fileDrop.containsDrag; anchors { fill: parent; margins: 6 } radius: Math.max(0, win.corner - 4); z: 30
        color: Qt.alpha(Theme.t.accent, 0.10); border.width: 2; border.color: Theme.t.accent
        Rectangle { anchors.centerIn: parent; width: dropWords.width + 36; height: 42; radius: 21; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            Label { id: dropWords; anchors.centerIn: parent; text: win.dropLabel !== "" ? win.dropLabel : "Drop to open in " + win.title; font.pixelSize: 13; font.weight: Font.DemiBold } } }
    Item { id: body; anchors { fill: parent; topMargin: win.bare ? 0 : win.padTop; bottomMargin: win.bare ? 0 : win.padBottom; rightMargin: win.bare ? 0 : win.padRight
                              leftMargin: win.bare ? 0 : Math.max(win.padLeft, win.sidebarWidth > 0 ? win.sidebarWidth + 24 : 0) } }
    Item { id: over; objectName: "glassOver"; anchors.fill: parent; z: 5; visible: !win.bare }
    Rail { id: sideRail; visible: win.sidebarWidth > 0 && !win.bare; x: 12; y: 64; z: 6; width: Math.max(win.sidebarWidth, 60); maxHeight: win.height - 64 - 14 }
    // (shown by opacity: hiding an island whose width comes from what's showing in it would hide what's in it for good)
    Island { id: toolIsland; bar: true; visible: !win.bare; opacity: width > 12 ? 1 : 0; enabled: width > 12; z: 7; rtl: true; anchors { right: parent.right; rightMargin: win.liftRight } y: win.topY
        color: win.lifted ? Theme.t.island : win.islandColor; border.color: win.lifted ? Theme.t.islandLine : win.islandLineColor }
    readonly property real titleEnd: titleIsland.x + titleIsland.width      // where the top left island ends, for islands beside it
    readonly property real toolStart: toolIsland.opacity > 0 ? toolIsland.x : width - 12     // and where the toolbar begins
    Island {   // close, minimise, maximise and the app's name: always top left
        id: titleIsland; bar: true; x: win.liftLeft; y: win.topY; z: 6; drags: true; visible: !win.bare
        color: win.lifted ? Theme.t.island : win.islandColor; border.color: win.lifted ? Theme.t.islandLine : win.islandLineColor
        Item { width: 4; height: 1 }
        Repeater {
            id: lights
            model: [["#FF5F57", "Close"], ["#FEBC2E", "Minimize"], ["#28C840", "Maximize"]]
            Rectangle {
                required property var modelData
                required property int index
                id: light
                width: 12; height: 12; radius: 6; color: modelData[0]; border.width: 1; border.color: "#22000000"; anchors.verticalCenter: parent.verticalCenter
                activeFocusOnTab: true
                Accessible.role: Accessible.Button; Accessible.name: index === 2 && win.maximised ? "Restore" : modelData[1]; Accessible.focusable: true
                Accessible.onPressAction: press()
                Keys.onPressed: function (e) {
                    if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { e.accepted = true; press() }
                    else if (index === 2 && layouts.able && (e.key === Qt.Key_Down || e.key === Qt.Key_Menu)) { e.accepted = true; layouts.byKeys = true; layouts.shown = true }
                }
                Rectangle { visible: light.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: 9; color: "transparent"; border.width: 2; border.color: Theme.t.accent }   // reached from the keyboard
                function press() {
                    if (index === 0) win.close()
                    else if (index === 1) win.showMinimized()
                    else if (win.maximised) win.showNormal()
                    else win.showMaximized()
                }
                MouseArea { anchors.fill: parent; anchors.margins: -3; hoverEnabled: true
                    onClicked: light.press()
                    // the fill button, held (or pointed at for a moment): the layouts
                    onPressAndHold: if (index === 2 && layouts.able) layouts.shown = true
                    onContainsMouseChanged: if (index === 2) { if (containsMouse) layoutsHover.restart(); else layoutsHover.stop() } }
            }
        }
        Label { visible: !win.lifted; text: win.title; font.pixelSize: 12; font.weight: Font.DemiBold; leftPadding: 4; rightPadding: win.heading !== "" ? 2 : 8; anchors.verticalCenter: parent.verticalCenter }   // (filled: the bar says it)
        Item { visible: win.lifted && win.heading === ""; width: 4; height: 1 }
        Label { visible: win.heading !== ""; text: win.heading; secondary: true; font.pixelSize: 12; rightPadding: 8; width: Math.min(implicitWidth, 240); elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
    }
    // The fill button's layouts: halves, thirds, two-thirds, quarters, all of it (Settings › Desktop & Dock can turn
    // them off). Huginn's shell does it, under its own compositor or KWin.
    Timer { id: layoutsHover; interval: 650; onTriggered: if (layouts.able) layouts.shown = true }
    MouseArea { anchors.fill: parent; z: 19; visible: layouts.shown; onClicked: layouts.shown = false }
    Rectangle {
        id: layouts
        property bool shown: false
        property bool byKeys: false           // opened from the keyboard: the first one is ready to press, and Escape goes back
        onShownChanged: {
            if (!byKeys) return
            if (shown) { snaps.itemAt(0).forceActiveFocus(Qt.TabFocusReason); return }
            byKeys = false
            lights.itemAt(2).forceActiveFocus(Qt.TabFocusReason)         // the third button, which opened them
        }
        Keys.onEscapePressed: shown = false
        readonly property bool able: typeof AppMenu !== "undefined" && AppMenu !== null && Settings.fillButtonLayouts !== false
        visible: shown; z: 20; x: 12; y: 48
        width: grid.width + 20; height: grid.height + 20; radius: 16
        color: Theme.t.dark ? Qt.rgba(0.11, 0.12, 0.15, 0.97) : Qt.rgba(0.98, 0.98, 0.99, 0.98); border.width: 1; border.color: Theme.t.islandLine
        transformOrigin: Item.TopLeft
        scale: shown ? 1 : 0.9
        Behavior on scale { NumberAnimation { duration: Theme.t.openMs ? 140 : 0; easing.type: Easing.OutCubic } }
        Grid {
            id: grid
            x: 10; y: 10; columns: 4; spacing: 8
            Repeater {
                id: snaps
                model: [["left", [[0, 0, .5, 1]]], ["right", [[.5, 0, .5, 1]]], ["top-half", [[0, 0, 1, .5]]], ["bottom-half", [[0, .5, 1, .5]]],
                        ["left-third", [[0, 0, .333, 1]]], ["middle-third", [[.333, 0, .334, 1]]], ["right-third", [[.667, 0, .333, 1]]], ["max", [[0, 0, 1, 1]]],
                        ["left-two-thirds", [[0, 0, .667, 1]]], ["right-two-thirds", [[.333, 0, .667, 1]]], ["top-left", [[0, 0, .5, .5]]], ["top-right", [[.5, 0, .5, .5]]],
                        ["bottom-left", [[0, .5, .5, .5]]], ["bottom-right", [[.5, .5, .5, .5]]]]
                PressRow {
                    id: snap
                    required property var modelData
                    across: true; name: modelData[0] === "max" ? "Fill the screen" : modelData[0].charAt(0).toUpperCase() + modelData[0].slice(1).replace(/-/g, " ")
                    onClicked: { layouts.byKeys = false; layouts.shown = false; AppMenu.snap(snap.modelData[0]) }
                    width: 56; height: 36; radius: 7; color: snap.hovered ? Qt.alpha(Theme.t.accent, 0.18) : Theme.t.hover
                    border.width: snap.hovered ? 1.5 : 1; border.color: snap.hovered ? Theme.t.accent : Theme.t.islandLine
                    Repeater {
                        model: parent.modelData[1]
                        Rectangle { required property var modelData; x: 4 + modelData[0] * 48; y: 4 + modelData[1] * 28; width: modelData[2] * 48; height: modelData[3] * 28; radius: 4
                            color: snap.hovered ? Theme.t.accent : Theme.t.text_secondary; opacity: 0.85 }
                    }
                }
            }
        }
    }
    MouseArea {   // resize from the bottom-right corner
        width: 16; height: 16; z: 9; anchors { right: parent.right; bottom: parent.bottom } cursorShape: Qt.SizeFDiagCursor
        onPressed: win.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
    }
}
