import QtQuick

// Dragging something out of a window, to a folder, the desktop or another app. One of these in the window, and a Grip on
// each thing that can be dragged:
//
//     DragOut { id: dragger; shelf: Backend.dragShelf; onTrouble: function (why, bad) { toast.say(why, bad) } }
//     …
//     DragOut.Grip { anchors.fill: parent; out: dragger; ask: function (ticket) { Backend.dragOut(ticket, modelData.path) }
//         onTapped: …open it… }
//
// `ask` has the backend put the file on its shelf (apps/huginn_dragout.py). The drag itself starts when it's there, if the
// button is still down. It offers only Copy: dragging out never moves the person's original. The drag belongs to this one
// item and not to the thing dragged, because a list may be made again while it goes on.
//
// A drag needs a mouse: whatever can be dragged out must also have a Copy the keyboard reaches.
Item {
    id: out
    property var shelf: null
    readonly property bool preparing: ticket > 0      // the file is being written
    property bool dragging: false                     // something of this window's is being dragged: it isn't for dropping here
    signal trouble(string why, bool bad)              // something to tell the person

    property int asked: 0
    property int ticket: 0                            // the file being waited for; 0 when none is
    property Item held: null                          // the Grip whose button is still down

    function take(grip) { held = grip; ticket = ++asked; grip.ask(ticket) }
    function letGo(grip) { if (held === grip) held = null }

    Connections { target: out.shelf
        function onFailed(ticket, why) { if (ticket === out.ticket) { out.ticket = 0; out.trouble("That can't be dragged: " + why, true) } }
        function onReady(ticket, urls) {
            if (ticket !== out.ticket) return
            out.ticket = 0
            if (out.held === null) out.trouble("It's ready now. Drag it once more.", false)       // (let go of while it was being written)
            else out.start(out.held, urls) } }

    function start(grip, urls) {
        Drag.mimeData = { "text/uri-list": urls.join("\r\n") + "\r\n" }
        // the picture that follows the pointer; without one (nothing is drawn yet) the drag goes on just the same
        if (!grip.tile.grabToImage(function (shot) { out.Drag.imageSource = shot.url; out.go() }, out.pointerSize(grip.tile))) go() }
    function pointerSize(tile) {
        var most = 160, k = Math.min(1, most / Math.max(1, tile.width, tile.height))
        return Qt.size(Math.max(1, Math.round(tile.width * k)), Math.max(1, Math.round(tile.height * k))) }
    function go() {
        var grip = held
        if (grip === null) return
        dragging = true
        Drag.active = true                            // (goes on until it's let go of, and only then comes back here)
        Drag.active = false
        dragging = false
        held = null
        if (grip) grip.reset() }                      // (the release went to the drag, so the grip never heard of it)
    Drag.dragType: Drag.Automatic
    Drag.supportedActions: Qt.CopyAction
    Drag.hotSpot.x: 20; Drag.hotSpot.y: 20

    // What makes the thing it's put in draggable. It is that thing's MouseArea, so a click on it is here too: `tapped`, which
    // unlike `clicked` doesn't come at the end of a pull. (A DragHandler would feel presses through whatever lies over it:
    // a pull on a floating button would take the photo under it along.)
    component Grip: MouseArea {
        id: grip
        required property DragOut out
        required property var ask                     // function (ticket): has the backend put the file on the shelf
        property Item tile: parent                    // what is drawn at the pointer
        signal tapped()
        property point from
        property bool pulled: false
        // the button is still down, as far as this knows, when a drag ends: switched off and on, it starts afresh
        function reset() { enabled = false; enabled = true; preventStealing = false }
        property int restingCursor: Qt.ArrowCursor
        cursorShape: out.preparing ? Qt.BusyCursor : restingCursor
        onPressed: function (m) {
            from = Qt.point(m.x, m.y); pulled = false
            preventStealing = m.source === Qt.MouseEventNotSynthesized }      // (the mouse drags; a finger scrolls the list it's in)
        onPositionChanged: function (m) {
            if (!pressed || pulled || !preventStealing) return
            if (Math.abs(m.x - from.x) + Math.abs(m.y - from.y) < Application.styleHints.startDragDistance) return
            pulled = true; out.take(grip) }
        function over() { preventStealing = false; out.letGo(grip) }
        onReleased: over()
        onCanceled: over()
        onClicked: if (!pulled) tapped()
        Component.onDestruction: if (out) out.letGo(grip)
    }

    // A button to drag by, for a window whose own thing can't be (a pull on Easel's canvas paints). Its click, and Return
    // from the keyboard, should copy what it drags.
    component Handle: Seg {
        id: handle
        required property DragOut out
        required property var ask
        property Item tile: handle
        icon: "image"; text: "Drag"
        Grip { anchors.fill: parent; out: handle.out; ask: handle.ask; tile: handle.tile; restingCursor: Qt.OpenHandCursor; onTapped: handle.clicked() }
    }
}
