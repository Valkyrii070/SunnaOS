import QtQuick

// A picture lying on a sheet (Sheets). Dragging moves it and its corner makes it bigger, keeping its shape; Sheets' own
// keys do the same for the one that's chosen. It's only told to the document when the button is let go, so a drag is one
// step of Undo and the sheet isn't saved and drawn again at every step of it.
Item {
    id: pic
    property var picture: ({})              // {id, x, y, w, h}, in the sheet's own pixels
    property bool chosen: false
    property real scrollX: 0                // where the sheet is scrolled to
    property real scrollY: 0
    signal pressed()
    signal placed(real px, real py, real w, real h)
    signal removed()

    property real movedX: 0                 // while it's being dragged
    property real movedY: 0
    property real grown: 1
    x: picture.x + movedX - scrollX; y: picture.y + movedY - scrollY
    width: picture.w * grown; height: picture.h * grown
    function letGo() {
        var at = [Math.max(0, picture.x + movedX), Math.max(0, picture.y + movedY), picture.w * grown, picture.h * grown]
        movedX = 0; movedY = 0; grown = 1
        placed(at[0], at[1], at[2], at[3])
    }

    Accessible.role: Accessible.Graphic
    Accessible.name: "Picture on the sheet"

    Image { anchors.fill: parent; source: Backend.pictureSource(pic.picture.id); asynchronous: true; mipmap: true }
    Rectangle { anchors { fill: parent; margins: -2 } visible: pic.chosen; color: "transparent"; border.width: 2; border.color: Theme.t.accent }
    MouseArea { anchors.fill: parent; cursorShape: pic.chosen ? Qt.SizeAllCursor : Qt.PointingHandCursor; preventStealing: true
        property point from
        onPressed: function (m) { from = mapToItem(pic.parent, m.x, m.y); pic.pressed() }
        onPositionChanged: function (m) { var p = mapToItem(pic.parent, m.x, m.y); pic.movedX = p.x - from.x; pic.movedY = p.y - from.y }
        onReleased: pic.letGo()
        onCanceled: { pic.movedX = 0; pic.movedY = 0 } }
    Rectangle { visible: pic.chosen; anchors { right: parent.right; bottom: parent.bottom; margins: -6 } width: 12; height: 12; radius: 3; color: Theme.t.accent
        MouseArea { anchors { fill: parent; margins: -4 } cursorShape: Qt.SizeFDiagCursor; preventStealing: true
            property real from
            property real was
            onPressed: function (m) { from = mapToItem(pic.parent, m.x, m.y).x; was = pic.width }
            onPositionChanged: function (m) { pic.grown = Math.max(16, was + mapToItem(pic.parent, m.x, m.y).x - from) / pic.picture.w }
            onReleased: pic.letGo()
            onCanceled: pic.grown = 1 } }
    Rectangle { visible: pic.chosen; width: 36; height: 36; radius: 13; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        x: (parent.width - width) / 2; y: pic.y > 48 ? -height - 8 : parent.height + 8
        Seg { x: 3; icon: "trash"; tip: "Delete the picture"; onClicked: pic.removed() } }
}
