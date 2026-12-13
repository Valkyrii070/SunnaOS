import QtQuick

// A segmented choice: options are [[id, label], ...]. Each option is a radio button to the keyboard (Tab, Space) and the
// screen reader, named with `name`.
Rectangle {
    id: seg
    property var options: []
    property string value: ""
    property int each: 96
    property string name: ""               // what's being chosen, for the screen reader (a settings row gives its title)
    signal picked(string v)
    width: options.length * each; height: 30; radius: Theme.t.radiusControl + 2; color: Theme.t.dark ? "#30000000" : "#1A141E28"
    Row { anchors { fill: parent; margins: 2 }
        Repeater { model: seg.options
            Rectangle { id: opt; required property var modelData; readonly property bool on: seg.value === String(modelData[0]); width: parent.width / seg.options.length; height: parent.height; radius: Theme.t.radiusControl
                color: on ? (Theme.t.dark ? "#38FFFFFF" : "#FFFFFF") : "transparent"
                activeFocusOnTab: true
                Accessible.role: Accessible.RadioButton; Accessible.name: (seg.name ? seg.name + ": " : "") + modelData[1]; Accessible.checkable: true; Accessible.checked: on
                Accessible.focusable: true; Accessible.onPressAction: seg.picked(String(modelData[0]))
                Keys.onPressed: function (e) { if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { seg.picked(String(opt.modelData[0])); e.accepted = true } }
                Label { anchors.centerIn: parent; text: modelData[1]; font.pixelSize: Theme.t.sizeControl; font.weight: parent.on ? Font.DemiBold : Font.Normal; width: Math.min(implicitWidth, parent.width - 8); elide: Text.ElideRight }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: seg.picked(String(modelData[0])) }
                Rectangle { visible: opt.activeFocus; anchors.fill: parent; anchors.margins: -2; radius: Theme.t.radiusControl + 2; color: "transparent"; border.width: 2; border.color: Theme.t.accent } } } }
}
