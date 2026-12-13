import QtQuick

// The Desktop folder's files, on the desktop (Settings › Desktop & Dock › Files on the desktop): icons on a grid that
// fills from the top right, downwards, so the widgets' side stays clear. Double-click opens; drag one to another cell
// to move it there (it stays), or out to an app (it opens there), a folder or the dock; files dropped here move into
// the Desktop folder (or are copied, when the app they come from only lets them be copied). Drag on the empty desktop for a selection box; Ctrl-click adds one or takes it away; dragging
// one of several chosen takes them all. A right-click asks the shell for its menu (Open, Show in Files, Move to Trash).
Item {
    id: desk
    signal menuWanted(var file, real x, real y)
    readonly property int cell: 104
    readonly property int topRoom: 44                   // under the top bar
    readonly property int bottomRoom: 116               // over the dock
    readonly property int columns: Math.max(1, Math.floor((width - 40) / cell))
    readonly property int rows: Math.max(1, Math.floor((height - topRoom - bottomRoom) / cell))
    readonly property bool calm: Theme.t.openMs <= 0    // Reduce Motion: things move at once
    property string picked: ""                          // the one clicked on last
    property var chosen: ({})                           // every one chosen: name -> true
    function isChosen(name) { return !!chosen[name] }
    function choose(names) { var c = {}; for (var i = 0; i < names.length; i++) c[names[i]] = true; chosen = c }
    function cellX(c) { return width - 20 - (c + 1) * cell }
    function cellY(r) { return topRoom + r * cell }
    function cellAt(x, y) {
        return { c: Math.max(0, Math.min(columns - 1, Math.floor((width - 20 - x) / cell))), r: Math.max(0, Math.min(rows - 1, Math.floor((y - topRoom) / cell))) }
    }
    // each file's cell: where it was put if that's on this screen's grid and free, else the next free one
    readonly property var laid: {
        var files = Stacks.desktop || [], places = Stacks.desktopPlaces || {}, taken = {}, out = [], waiting = []
        for (var i = 0; i < files.length; i++) {
            var p = places[files[i].name]
            if (p && p[0] < columns && p[1] < rows && !taken[p[0] + ":" + p[1]]) { taken[p[0] + ":" + p[1]] = true; out.push({ file: files[i], c: p[0], r: p[1] }) }
            else waiting.push(files[i])
        }
        var c = 0, r = 0
        for (var k = 0; k < waiting.length; k++) {
            while (c < columns && taken[c + ":" + r]) { r++; if (r >= rows) { r = 0; c++ } }
            if (c >= columns) break                     // more files than the screen holds: the rest are in Files
            taken[c + ":" + r] = true; out.push({ file: waiting[k], c: c, r: r })
        }
        return out
    }
    // what a drag of this one carries: it, or every one chosen when it's one of them
    function urlsFor(name) {
        var out = []
        for (var i = 0; i < laid.length; i++)
            if (laid[i].file.name === name || (isChosen(name) && isChosen(laid[i].file.name))) out.push(laid[i].file.url)
        return out
    }

    DropArea {
        anchors.fill: parent
        onDropped: function (d) {
            var at = desk.cellAt(d.x, d.y)
            if (d.source && d.source.deskName) { Stacks.placeOnDesktop(d.source.deskName, at.c, at.r); d.accept(Qt.IgnoreAction) }
            else if (d.hasUrls) {
                var keep = !(d.supportedActions & Qt.MoveAction)      // the app only lets it be copied: its own file stays
                Stacks.dropOnDesktop(d.urls.map(function (u) { return u.toString() }), at.c, at.r, keep); d.accept(keep ? Qt.CopyAction : Qt.MoveAction)
            }
        }
    }

    // the selection box: drag on the empty desktop (a click there chooses nothing)
    MouseArea {
        id: band
        anchors.fill: parent; z: -1; acceptedButtons: Qt.LeftButton
        property point from: Qt.point(0, 0)
        property rect box: Qt.rect(0, 0, 0, 0)
        property var before: ({})
        onPressed: function (m) {
            from = Qt.point(m.x, m.y); box = Qt.rect(m.x, m.y, 0, 0)
            before = (m.modifiers & Qt.ControlModifier) ? desk.chosen : ({})
            if (!(m.modifiers & Qt.ControlModifier)) { desk.chosen = ({}); desk.picked = "" }
        }
        onPositionChanged: function (m) {
            if (!pressed) return
            box = Qt.rect(Math.min(from.x, m.x), Math.min(from.y, m.y), Math.abs(m.x - from.x), Math.abs(m.y - from.y))
            var c = {}, k
            for (k in before) c[k] = true
            for (var i = 0; i < desk.laid.length; i++) {
                var x = desk.cellX(desk.laid[i].c) + 14, y = desk.cellY(desk.laid[i].r) + 8, w = desk.cell - 28, h = desk.cell - 16
                if (x < box.x + box.width && x + w > box.x && y < box.y + box.height && y + h > box.y) c[desk.laid[i].file.name] = true
            }
            desk.chosen = c
        }
        onReleased: box = Qt.rect(0, 0, 0, 0)
    }
    Rectangle {
        visible: band.pressed && band.box.width > 2 && band.box.height > 2
        x: band.box.x; y: band.box.y; width: band.box.width; height: band.box.height; radius: 6
        color: Qt.alpha(Theme.t.accent, 0.16); border.width: 1; border.color: Qt.alpha(Theme.t.accent, 0.8)
    }

    Repeater {
        model: desk.laid
        Item {
            id: icon
            required property var modelData
            readonly property string deskName: modelData.file.name
            readonly property bool on: desk.isChosen(deskName) || desk.picked === deskName
            x: desk.cellX(modelData.c); y: desk.cellY(modelData.r); width: desk.cell; height: desk.cell
            // moving to a new cell glides there, and a new file arrives with a small lift
            Behavior on x { enabled: !drag.active && !desk.calm; NumberAnimation { duration: 280; easing.type: Easing.OutQuint } }
            Behavior on y { enabled: !drag.active && !desk.calm; NumberAnimation { duration: 280; easing.type: Easing.OutQuint } }
            opacity: 0; scale: 0.9
            Component.onCompleted: { opacity = 1; scale = 1 }
            Behavior on opacity { enabled: !desk.calm; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
            Behavior on scale { enabled: !desk.calm; NumberAnimation { duration: 260; easing.type: Easing.OutBack; easing.overshoot: 1.4 } }
            Rectangle { anchors.fill: parent; anchors.margins: 4; radius: 14
                color: icon.on ? Qt.alpha(Theme.t.accent, 0.28) : hit.containsMouse ? Qt.rgba(1, 1, 1, 0.09) : "transparent"
                border.width: icon.on ? 1 : 0; border.color: Qt.alpha(Theme.t.accent, 0.7)
                Behavior on color { enabled: !desk.calm; ColorAnimation { duration: 140 } } }
            Item { id: art; width: 52; height: 52; anchors.horizontalCenter: parent.horizontalCenter; y: 10
                scale: hit.pressed ? 0.94 : hit.containsMouse ? 1.07 : 1
                Behavior on scale { enabled: !desk.calm; NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                FileArt { file: icon.modelData.file; size: 52 } }
            Text { x: 6; y: 66; width: parent.width - 12; height: 32; text: icon.deskName; color: "#FFFFFF"; style: Text.Raised; styleColor: "#B0000000"
                font.pixelSize: 12; font.family: Theme.t.font; font.weight: Font.Medium; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WrapAnywhere
                maximumLineCount: 2; elide: Text.ElideRight; lineHeight: 0.95 }
            MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.LeftButton | Qt.RightButton
                activeFocusOnTab: true; Accessible.role: Accessible.Button; Accessible.name: icon.deskName
                Accessible.onPressAction: Stacks.open(icon.modelData.file.path); Keys.onReturnPressed: Stacks.open(icon.modelData.file.path)
                onPressed: function (m) {
                    // a picture of it to carry while it's dragged (ready before the drag starts)
                    icon.grabToImage(function (r) { icon.Drag.imageSource = r.url }, Qt.size(icon.width, icon.height))
                    if (m.button === Qt.LeftButton && !(m.modifiers & Qt.ControlModifier) && !desk.isChosen(icon.deskName)) desk.choose([icon.deskName])
                }
                onClicked: function (m) {
                    if (m.button === Qt.LeftButton && (m.modifiers & Qt.ControlModifier)) {   // Ctrl-click: one more, or one less
                        var c = {}, k; for (k in desk.chosen) c[k] = true
                        if (c[icon.deskName]) delete c[icon.deskName]; else c[icon.deskName] = true
                        desk.chosen = c; desk.picked = icon.deskName; return
                    }
                    if (m.button === Qt.LeftButton) desk.choose([icon.deskName])
                    desk.picked = icon.deskName
                    if (m.button === Qt.RightButton) { var p = mapToItem(desk, m.x, m.y); desk.menuWanted(icon.modelData.file, p.x, p.y) }
                }
                onDoubleClicked: function (m) { if (m.button === Qt.LeftButton) Stacks.open(icon.modelData.file.path) } }
            DragHandler { id: drag; target: null; acceptedButtons: Qt.LeftButton }
            Drag.active: drag.active
            Drag.dragType: Drag.Automatic
            Drag.supportedActions: Qt.CopyAction | Qt.MoveAction
            Drag.hotSpot.x: width / 2; Drag.hotSpot.y: 34
            Drag.mimeData: ({ "text/uri-list": desk.urlsFor(icon.deskName).join("\r\n") })
        }
    }
}
