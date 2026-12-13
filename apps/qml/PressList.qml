import QtQuick

// A long list of PressRows: one Tab stop, however many there are. Tab comes to the chosen row (or the first one that
// shows), the arrows go on from there, and Tab again leaves the list. Its rows say activeFocusOnTab: false.
ListView {
    id: list
    property int chosen: -1                  // the number of the row Tab comes to, or -1
    property Item again: null                // the row that took the keyboard back as the list was made again (PressRow)
    currentIndex: -1
    onCurrentIndexChanged: {                 // given new rows, a list always makes its first one current, and gives it the keyboard: not here
        if (currentIndex < 0) return
        var first = currentItem, back = again
        again = null
        currentIndex = -1
        if (back && activeFocus) back.forceActiveFocus(Qt.TabFocusReason)
        else if (first) first.focus = false
    }
    keyNavigationEnabled: false
    activeFocusOnTab: !activeFocus           // (not while a row has it, or Shift+Tab would only come back)
    onActiveFocusChanged: if (activeFocus) Qt.callLater(enter)       // (later: when the list is made again, the row the keyboard was on takes it back first)
    function enter() {
        if (!activeFocus || count === 0) return
        var w = list.Window.window
        if (!w || w.activeFocusItem !== list) return                 // a row has it already
        var i = chosen >= 0 && chosen < count ? chosen : indexAt(4, contentY + 4)
        if (i < 0) i = 0
        positionViewAtIndex(i, ListView.Contain)
        if (w.activeFocusItem !== list) return                       // (that made the rows, and the one it was on took it)
        var row = itemAtIndex(i)
        if (row) row.forceActiveFocus(Qt.TabFocusReason)
    }
}
