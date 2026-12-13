import QtQuick

// Choosing a colour, the same in every app: a field and a bar for any colour, the theme's, the app's own and those used
// lately in any app, one typed in, or one taken from anywhere on the screen.
//
//     ColourPanel { colours: Backend.colours; current: …the colour now…; subject: …what it's for…
//         onChosen: function (c) { … } }
//
// `chosen` comes at every step while something is dragged, `settled` once at its end; a click gives both. Use chosen
// where the app makes one step of Undo of them all (`began` says that they start), settled where each would be one.
// `subject` says what is being coloured: when it changes, or the panel goes, a colour still being taken from the screen
// is dropped, so it can't end up on another thing.
//
// From the keyboard: Tab goes from part to part, the arrows move in the field, the bar and along a row of colours.
Column {
    id: panel
    property var colours: null
    property string current: ""
    property string subject: ""
    property var own: []                                  // the app's own colours
    property string ownTitle: "COLOURS"
    property bool canBeNone: false
    property int fieldHeight: 150
    signal began()
    signal chosen(string colour)                          // "" is none
    signal settled(string colour)

    width: 292; spacing: 10
    property real hue: 0.6                                // what the field and the bar show: kept apart from the colour, as
    property real sat: 0.8                                // a grey has no hue of its own, and black no strength
    property real val: 0.9
    property string sent: ""                              // the last one this chose itself
    property int ticket: 0                                // the colour from the screen being waited for; 0 when none is
    property int asked: 0

    onCurrentChanged: follow()
    property string keyedFor: ""                          // the subject the arrow keys were changing
    onSubjectChanged: { ticket = 0; soon.stop(); sent = ""; follow() }
    onVisibleChanged: { ticket = 0; if (visible) open(); else if (soon.running) settle() }
    Component.onCompleted: { follow(); if (visible) open() }
    function open() { if (colours) colours.look() }
    function follow() {
        typed.text = current
        if (same(current, sent)) return
        sent = ""
        pointAt(current)
    }
    function pointAt(colour) {                            // the marker and the bar go to a colour that wasn't mixed with them
        if (colour === "") return
        var c = Qt.color(colour)
        if (c.hsvHue >= 0) hue = c.hsvHue
        sat = c.hsvSaturation; val = c.hsvValue
    }
    function same(a, b) { return String(a).toLowerCase() === String(b).toLowerCase() }
    function mix() { sent = Qt.hsva(hue, sat, val, 1).toString(); typed.text = sent; chosen(sent) }
    function settle() {
        var keys = soon.running; soon.stop()
        if (sent !== "" && (!keys || subject === keyedFor)) { colours.used(sent); settled(sent) } }
    function choose(c) { began(); pointAt(c); sent = c; chosen(c); if (c !== "") colours.used(c); settled(c) }
    function to(value) { return Math.max(0, Math.min(1, value)) }
    // a key held down goes on changing it: it's settled when it has been still for a moment
    Timer { id: soon; interval: 600; onTriggered: if (panel.subject === panel.keyedFor) panel.settle() }
    function keyed() { if (!soon.running) { keyedFor = subject; began() } soon.restart() }

    Connections { target: panel.colours
        function onPicked(ticket, colour) { if (ticket !== panel.ticket) return; panel.ticket = 0; if (colour !== "") panel.choose(colour) }
        function onTrouble(why) { note.text = why } }

    Item { width: parent.width; height: panel.fieldHeight
        Rectangle { id: field; objectName: "colourField"; width: parent.width - 36; height: parent.height; radius: 10; color: Qt.hsva(panel.hue, 1, 1, 1)
            activeFocusOnTab: true; Accessible.role: Accessible.Slider; Accessible.name: "How strong and how bright the colour is"
            Accessible.description: Math.round(panel.sat * 100) + "% strong, " + Math.round(panel.val * 100) + "% bright"
            Keys.onPressed: function (e) {
                var d = { [Qt.Key_Left]: [-1, 0], [Qt.Key_Right]: [1, 0], [Qt.Key_Up]: [0, 1], [Qt.Key_Down]: [0, -1] }[e.key]
                if (!d) return
                var step = e.modifiers & Qt.ShiftModifier ? 0.1 : 0.01
                panel.keyed(); panel.sat = panel.to(panel.sat + d[0] * step); panel.val = panel.to(panel.val + d[1] * step); panel.mix(); e.accepted = true }
            Rectangle { anchors.fill: parent; radius: 10; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "#FFFFFFFF" } GradientStop { position: 1; color: "#00FFFFFF" } } }
            Rectangle { anchors.fill: parent; radius: 10; gradient: Gradient { GradientStop { position: 0; color: "#00000000" } GradientStop { position: 1; color: "#FF000000" } } }
            Rectangle { anchors { fill: parent; margins: -3 } radius: 13; visible: field.activeFocus; color: "transparent"; border.width: 2; border.color: Theme.t.accent }
            Rectangle { x: panel.sat * parent.width - 8; y: (1 - panel.val) * parent.height - 8; width: 16; height: 16; radius: 8; color: "transparent"; border.width: 2; border.color: "#FFFFFF"
                Rectangle { anchors { fill: parent; margins: 2 } radius: 6; color: "transparent"; border.width: 1; border.color: "#80000000" } }
            MouseArea { anchors.fill: parent; preventStealing: true
                function at(m) { panel.sat = panel.to(m.x / width); panel.val = 1 - panel.to(m.y / height); panel.mix() }
                onPressed: function (m) { panel.began(); at(m) }
                onPositionChanged: function (m) { at(m) }
                onReleased: panel.settle() } }
        Rectangle { id: bar; objectName: "hueBar"; x: parent.width - 24; width: 24; height: parent.height; radius: 10
            activeFocusOnTab: true; Accessible.role: Accessible.Slider; Accessible.name: "Which colour"; Accessible.description: Math.round(panel.hue * 360) + " degrees"
            Keys.onPressed: function (e) {
                if (e.key !== Qt.Key_Up && e.key !== Qt.Key_Down) return
                var step = (e.modifiers & Qt.ShiftModifier ? 10 : 1) / 360 * (e.key === Qt.Key_Up ? -1 : 1)
                panel.keyed(); panel.hue = Math.min(0.999, panel.to(panel.hue + step)); panel.mix(); e.accepted = true }
            gradient: Gradient { GradientStop { position: 0; color: "#FF0000" } GradientStop { position: 0.17; color: "#FFFF00" } GradientStop { position: 0.33; color: "#00FF00" }
                                 GradientStop { position: 0.5; color: "#00FFFF" } GradientStop { position: 0.67; color: "#0000FF" } GradientStop { position: 0.83; color: "#FF00FF" } GradientStop { position: 1; color: "#FF0000" } }
            Rectangle { anchors { fill: parent; margins: -3 } radius: 13; visible: bar.activeFocus; color: "transparent"; border.width: 2; border.color: Theme.t.accent }
            Rectangle { y: panel.hue * parent.height - 3; width: parent.width; height: 6; radius: 3; color: "transparent"; border.width: 2; border.color: "#FFFFFF" }
            MouseArea { anchors.fill: parent; preventStealing: true
                function at(m) { panel.hue = Math.min(0.999, panel.to(m.y / height)); panel.mix() }
                onPressed: function (m) { panel.began(); at(m) }
                onPositionChanged: function (m) { at(m) }
                onReleased: panel.settle() } } }

    Row { spacing: 6; width: parent.width
        Rectangle { id: sample; width: 30; height: 30; radius: 9; border.width: 1; border.color: Theme.t.islandLine
            readonly property string shown: panel.sent || panel.current       // (the app may only take it once it's settled)
            color: shown !== "" ? shown : "transparent"
            Rectangle { visible: sample.shown === ""; anchors.centerIn: parent; width: 30; height: 2; rotation: -45; color: Theme.t.danger } }
        TextBox { id: typed; objectName: "typedColour"; width: panel.width - 36 - screenBtn.width - 6 - (noneBtn.visible ? noneBtn.width + 6 : 0); height: 30; mono: true
            placeholder: "#RRGGBB"; name: "The colour, typed: #RRGGBB, rgb(…) or hsl(…)"
            onEdited: note.text = ""
            onAccepted: { var c = panel.colours.read(text); if (c !== "") { note.text = ""; panel.choose(c) } else note.text = "That isn't a colour. Try #3DD6B5, rgb(61, 214, 181) or hsl(167, 65%, 54%)." } }
        Seg { id: noneBtn; visible: panel.canBeNone; text: "None"; on: panel.current === ""; onClicked: panel.choose("") }
        Seg { id: screenBtn; objectName: "fromScreen"; icon: "picker"; tip: "Take a colour from anywhere on the screen"; on: panel.ticket > 0
            onClicked: { note.text = ""; panel.ticket = ++panel.asked; panel.colours.fromScreen(panel.ticket) } } }
    Label { id: note; visible: text !== ""; text: ""; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: Theme.t.sizeCaption; color: Theme.t.danger }

    Dots { title: "THEME"; list: [Theme.t.accent, Theme.t.glowA, Theme.t.glowB, Theme.t.tintA, Theme.t.tintB, "#FFFFFF", "#8A9099", "#15181C"] }
    Dots { title: panel.ownTitle; list: panel.own }
    Dots { title: "USED LATELY"; list: panel.colours ? panel.colours.recent : [] }

    // a row of colours to click; Tab comes to the row, and the arrows go along it
    component Dots: Column {
        id: dots
        property string title: ""
        property var list: []
        property int at: 0
        function go(by) { at = Math.max(0, Math.min(list.length - 1, at + by)); each.itemAt(at).forceActiveFocus() }
        visible: list.length > 0; width: parent.width; spacing: 5
        onListChanged: at = 0
        Label { text: dots.title; secondary: true; font.pixelSize: 10; font.weight: Font.DemiBold }
        Flow { width: parent.width; spacing: 6
            Repeater { id: each; model: dots.list
                Pressable { id: dot; required property var modelData; required property int index; width: 24; height: 24; radius: 8
                    readonly property bool now: panel.same(modelData, panel.current)
                    activeFocusOnTab: index === dots.at; color: modelData
                    border.width: now ? 3 : 1; border.color: now ? Theme.t.accent : Theme.t.islandLine
                    name: "Colour " + modelData; Accessible.checkable: true; Accessible.checked: now
                    Keys.onLeftPressed: dots.go(-1)
                    Keys.onRightPressed: dots.go(1)
                    onClicked: { dots.at = index; panel.choose(String(modelData)) } } } }
    }
}
