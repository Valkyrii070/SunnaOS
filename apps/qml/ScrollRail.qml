import QtQuick

// A scrollbar for a Flickable: a thin rounded thumb at its right edge, there only when there's more than fits. It
// widens under the pointer and can be dragged, or clicked above or below the thumb to go a page that way.
//   Flickable { id: list … }  ScrollRail { flick: list }   (a sibling, laid over the list's right edge)
Item {
    id: rail
    property Flickable flick: null
    property real inset: 3
    readonly property bool needed: !!flick && flick.contentHeight > flick.height + 1
    readonly property real track: height - 2 * inset
    readonly property real thumb: needed ? Math.max(28, track * flick.height / flick.contentHeight) : track
    readonly property real span: Math.max(1, flick ? flick.contentHeight - flick.height : 1)
    visible: needed
    width: area.containsMouse || area.pressed ? 10 : 6
    Behavior on width { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    anchors { right: flick ? flick.right : undefined; top: flick ? flick.top : undefined; bottom: flick ? flick.bottom : undefined; rightMargin: 2 }
    z: 50
    Rectangle {
        id: knob
        x: 0; width: parent.width; radius: width / 2
        height: rail.thumb
        y: rail.inset + (rail.flick ? Math.max(0, Math.min(1, rail.flick.contentY / rail.span)) : 0) * (rail.track - rail.thumb)
        color: Theme.t.text
        opacity: area.pressed ? 0.55 : area.containsMouse ? 0.42 : (rail.flick && rail.flick.moving ? 0.38 : 0.24)
        Behavior on opacity { NumberAnimation { duration: 150 } }
    }
    MouseArea {
        id: area
        anchors { fill: parent; leftMargin: -6 }
        hoverEnabled: true; preventStealing: true
        property real grabbed: -1
        onPressed: function (m) {
            if (m.y >= knob.y && m.y <= knob.y + knob.height) { grabbed = m.y - knob.y; return }
            grabbed = -1                                     // a click beside the thumb: a page that way
            var f = rail.flick, page = f.height * 0.9
            f.contentY = Math.max(0, Math.min(rail.span, f.contentY + (m.y < knob.y ? -page : page)))
        }
        onPositionChanged: function (m) {
            if (!pressed || grabbed < 0) return
            var share = (m.y - grabbed - rail.inset) / Math.max(1, rail.track - rail.thumb)
            rail.flick.contentY = Math.max(0, Math.min(1, share)) * rail.span
        }
        onReleased: grabbed = -1
    }
}
