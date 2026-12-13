import QtQuick

Text {
    property bool secondary: false
    color: secondary ? Theme.t.text_secondary : Theme.t.text
    font.family: Theme.t.font
    font.pixelSize: Theme.t.sizeBody
    renderType: Text.NativeRendering
}
