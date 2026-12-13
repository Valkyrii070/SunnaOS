import QtQuick

// A Pressable that is one of a list (rows, covers, letters): the arrow keys go from one to the next, Home and End to the
// first and last, and the list scrolls to show it. Give a long list one Tab stop (activeFocusOnTab: index === 0, or the
// chosen one) and the arrows do the rest.
Pressable {
    id: row
    property bool opens: false               // a click chooses it and a double click opens it: Return opens it too (Space chooses)
    property bool across: false              // it sits in lines of several: Left and Right go along, Up and Down to the next line
    property bool arrows: true               // false: whoever uses it answers the arrow keys (a calendar's days)
    property string rowKey: ""               // what it is, for a list that's made again as it changes: the keyboard stays on it
    readonly property bool pressRow: true
    readonly property bool inView: !!ListView.view   // (at either end the list would take the arrow and move by its own count)
    signal reached()                         // an arrow key came to it

    // what scrolls round it (a list, or a page), or null
    function scroller() {
        for (var p = row.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.contentItem !== undefined && p.returnToBounds !== undefined) return p
        return null
    }
    function rowsIn(item, out) {
        for (var i = 0; i < item.children.length; i++) {
            var c = item.children[i]
            if (!c.visible) continue
            if (c.pressRow !== true) rowsIn(c, out)
            else if (c.enabled) out.push(c)
        }
        return out
    }
    readonly property int ringRoom: 4        // kept clear round it when it's scrolled into view, so its ring shows whole
    function reveal() {
        var f = scroller()
        if (!f) return
        var top = row.mapToItem(f.contentItem, 0, 0).y - ringRoom
        var bottom = top + row.height + 2 * ringRoom
        var first = f.originY, last = Math.max(first, f.originY + f.contentHeight - f.height)
        if (top < f.contentY) f.contentY = Math.max(first, top)
        else if (bottom > f.contentY + f.height) f.contentY = Math.min(last, bottom - f.height)
    }
    function arrive() { row.forceActiveFocus(Qt.TabFocusReason); reveal(); row.reached() }
    // The four ways to go. Each takes the keyboard there and says true, or says false when there's nowhere to go.
    function goAlong(by) { return goTo(function (at) { return at + by }) }            // to the next row (1) or the one before (-1)
    function goFirst() { return goTo(function (at, count) { return 0 }) }
    function goLast() { return goTo(function (at, count) { return count - 1 }) }
    function goLine(by) {                    // to the line below (1) or above (-1), to whichever row is nearest to straight up or down
        if (!arrows) return false
        var all = siblings(), me = row.mapToItem(null, 0, 0)
        var best = null, bestDown = 0, bestAside = 0
        for (var i = 0; i < all.length; i++) {
            var p = all[i].mapToItem(null, 0, 0)
            var down = (p.y - me.y) * by, aside = Math.abs(p.x - me.x)
            if (down < row.height / 2) continue          // on this line, or the other way
            if (!best || down < bestDown || (down === bestDown && aside < bestAside)) { best = all[i]; bestDown = down; bestAside = aside }
        }
        if (best) best.arrive()
        return best !== null
    }
    function siblings() {
        var f = scroller()
        return rowsIn(f ? f.contentItem : row.parent, [])
    }
    // pick(here, how many): the number of the row to go to
    function goTo(pick) {
        if (!arrows) return false
        var view = row.ListView.view
        return view ? goInView(view, pick) : goAmong(siblings(), pick)
    }
    function goInView(view, pick) {          // only some of a long list's rows exist at once, so its own numbers say which is next
        var here = view.indexAt(row.x + 1, row.y + 1), to = pick(here, view.count)
        if (here < 0 || to < 0 || to >= view.count || to === here) return false
        view.positionViewAtIndex(to, ListView.Contain)
        var next = view.itemAtIndex(to)
        if (!next || !next.arrive) return false
        next.arrive()
        return true
    }
    function goAmong(all, pick) {
        var here = all.indexOf(row), next = here < 0 ? null : all[pick(here, all.length)]
        if (!next || next === row) return false
        next.arrive()
        return true
    }
    function press(e) {
        row.modifiers = e.modifiers
        if (row.opens) row.doubleClicked(); else row.clicked()
    }
    Keys.onUpPressed: function (e) { e.accepted = (across ? goLine(-1) : goAlong(-1)) || (arrows && inView) }
    Keys.onDownPressed: function (e) { e.accepted = (across ? goLine(1) : goAlong(1)) || (arrows && inView) }
    Keys.onLeftPressed: function (e) { e.accepted = across && goAlong(-1) }
    Keys.onRightPressed: function (e) { e.accepted = across && goAlong(1) }
    Keys.onReturnPressed: function (e) { row.press(e) }
    Keys.onEnterPressed: function (e) { row.press(e) }
    Accessible.onPressAction: if (row.opens) row.doubleClicked()      // (after the click, which chose it)

    Keys.onPressed: function (e) {
        if (!arrows || e.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) return
        if (e.key === Qt.Key_Home) { goFirst(); e.accepted = true }
        else if (e.key === Qt.Key_End) { goLast(); e.accepted = true }
    }

    onActiveFocusChanged: if (activeFocus) {
        reveal()
        var w = row.Window.window
        if (w && w.keptRow !== undefined && row.rowKey !== "") w.keptRow = row.rowKey
    }
    Component.onCompleted: {
        if (rowKey === "") return
        var w = row.Window.window
        if (!w || w.keptRow !== rowKey) return
        // only when the keyboard was left with nothing: no item, the list round it, or the old row this one stands in for (about to go)
        var has = w.activeFocusItem, mine = !has || has === w.contentItem
        for (var p = row.parent; !mine && p; p = p.parent) mine = p === has
        for (var q = has; !mine && q; q = q.parent) mine = q.pressRow === true && q.rowKey === rowKey
        if (!mine) return
        row.forceActiveFocus(Qt.TabFocusReason)
        if (row.ListView.view && row.ListView.view.again !== undefined) row.ListView.view.again = row
    }
}
