import QtQuick

// A slim bar: progress, usage, or (with `interactive`) a slider. As a slider it's reached with Tab too: the arrows
// move it a little (Page Up and Page Down a tenth), Home and End to its ends; a screen reader hears it as a slider
// called `name`, with its value.
Rectangle {
    id: m
    property real value: 0
    property bool interactive: false
    property color fill: Theme.t.accent
    property string name: ""
    property string valueText: ""                       // how the value reads aloud (a percentage, unless it says)
    signal moved(real v)
    // (what Qt's accessibility reads for a slider's value)
    readonly property real minimumValue: 0
    readonly property real maximumValue: 1
    readonly property real stepSize: 0.01
    height: 6; radius: 3; color: Theme.t.dark ? "#26FFFFFF" : "#26141E28"
    readonly property real frac: Math.max(0, Math.min(1, m.value))
    // the thumb's middle is where a click puts it (the bar runs from half a thumb in to half a thumb from the end)
    readonly property real thumbX: 7 + frac * Math.max(0, width - 14)
    Rectangle { width: m.interactive ? m.thumbX : m.frac * parent.width; height: parent.height; radius: 3; color: m.fill }
    Rectangle { visible: m.interactive; width: 14; height: 14; radius: 7; y: -4; x: m.thumbX - 7; color: "#FFFFFF"
        border.width: m.activeFocus ? 2 : 1; border.color: m.activeFocus ? Theme.t.accent : Theme.t.capsule_border }
    MouseArea { enabled: m.interactive; anchors.fill: parent; anchors.margins: -8
        function at(mx) { m.moved(Math.max(0, Math.min(1, (mx - 8 - 7) / Math.max(1, m.width - 14)))) }
        onPressed: function (e) { at(e.x) } onPositionChanged: function (e) { at(e.x) } }

    activeFocusOnTab: interactive
    Accessible.role: interactive ? Accessible.Slider : Accessible.ProgressBar
    Accessible.name: name
    Accessible.description: valueText !== "" ? valueText : Math.round(frac * 100) + "%"
    Accessible.focusable: interactive
    function step(by) { m.moved(Math.max(0, Math.min(1, m.frac + by))) }
    Keys.onShortcutOverride: function (e) {                // (the app's own arrow keys wait while a slider has them)
        e.accepted = interactive && [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End].indexOf(e.key) >= 0
                     && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))
    }
    Keys.onPressed: function (e) {
        if (!interactive || (e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) return
        if (e.key === Qt.Key_Left || e.key === Qt.Key_Down) step(-0.01)
        else if (e.key === Qt.Key_Right || e.key === Qt.Key_Up) step(0.01)
        else if (e.key === Qt.Key_PageDown) step(-0.1)
        else if (e.key === Qt.Key_PageUp) step(0.1)
        else if (e.key === Qt.Key_Home) m.moved(0)
        else if (e.key === Qt.Key_End) m.moved(1)
        else return
        e.accepted = true
    }
}
