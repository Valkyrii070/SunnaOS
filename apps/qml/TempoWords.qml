import QtQuick

// Which of some buttons show their words, when there isn't room for all of them. The others show only their icon, with
// the words as its tip. A button that can give up its words says what they are in a property of its own ("" when it has none just now):
//
//     Seg { property string word: "Mixer"; icon: "sliders"; text: words.shown(word); tip: word }
//
// Everything is worked out from the words themselves and not from how wide the buttons are just now, which would go
// round in a circle: a button without its words leaves room for them.
Item {
    id: words
    property var buttons: []                    // all the buttons, the first to keep its words first
    property real room: 0                       // how wide all the words together may be
    readonly property int iconOnly: 30          // a Seg with only an icon
    readonly property var kept: {
        var left = room, keep = []
        for (var i = 0; i < buttons.length; i++) {
            if (!buttons[i].visible || !buttons[i].word) continue
            left -= extra(buttons[i].word)
            if (left < 0) break
            keep.push(buttons[i].word)
        }
        return keep
    }
    visible: false
    function shown(word) { return kept.indexOf(word) >= 0 ? word : "" }

    // How much wider a Seg is with its icon and these words than with its icon alone: its edges (22), the icon (15) and the gap.
    function extra(word) { return Math.ceil(metrics.advanceWidth(word)) + 22 + 15 + Theme.t.spaceSm - iconOnly }
    // How wide an Island is with these in it, when none of them shows its words.
    function barWidth(items) {
        var total = 0, count = 0
        for (var i = 0; i < items.length; i++) {
            if (!items[i].visible) continue
            total += items[i].word === undefined ? items[i].width : iconOnly       // (also one whose word is "" for now: asking its width would go round)
            count++
        }
        return count ? total + (count - 1) * Theme.t.spaceXs + 10 : 0
    }
    FontMetrics { id: metrics; font.family: Theme.t.font; font.pixelSize: Theme.t.sizeControl; font.weight: Font.DemiBold }     // (a lit button's)
}
