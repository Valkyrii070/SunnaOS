import QtQuick

Text {
    property bool secondary: false
    textFormat: Text.PlainText                // (names and subjects come from anywhere: read as HTML, one could fetch a picture)
    color: secondary ? Theme.t.text_secondary : Theme.t.text
    font.family: Theme.t.font
    font.pixelSize: Theme.t.sizeBody
    renderType: Text.NativeRendering
}
