import QtQuick

// A game's frame times as bars, oldest at the left: each bar one frame (or the longest of a few, GameTest thins
// them), its height the time it took. A faint line marks a 60-a-second frame (16.7 ms) and, when the frames are
// slower than that, a 30-a-second one; a bar more than twice the usual frame (a hitch) is drawn in `hitchInk`.
Canvas {
    id: g
    property var values: []
    property color ink: "#7FB2FF"
    property color hitchInk: "#F5C46B"
    property color guideInk: Qt.rgba(1, 1, 1, 0.22)
    readonly property real usual: {
        var v = (values || []).slice().sort(function (a, b) { return a - b })
        return v.length ? v[Math.floor(v.length / 2)] : 16.7
    }
    readonly property real ceilMs: {
        var m = 0
        for (var i = 0; i < (values || []).length; i++) m = Math.max(m, values[i])
        return Math.max(usual > 17.5 ? 36 : 20, m * 1.08)
    }
    onValuesChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        var c = getContext("2d")
        c.reset()
        var v = values || [], n = v.length
        if (!n) return
        function y(ms) { return height - Math.min(1, ms / ceilMs) * height }
        c.strokeStyle = guideInk; c.lineWidth = 1
        var guides = usual > 17.5 ? [16.7, 33.3] : [16.7]
        for (var k = 0; k < guides.length; k++) {
            if (guides[k] >= ceilMs) continue
            c.beginPath(); c.setLineDash([3, 3]); c.moveTo(0, Math.round(y(guides[k])) + 0.5); c.lineTo(width, Math.round(y(guides[k])) + 0.5); c.stroke()
        }
        c.setLineDash([])
        var w = width / n, hitch = Math.max(2 * usual, usual + 5)
        for (var i = 0; i < n; i++) {
            c.fillStyle = v[i] > hitch ? hitchInk : ink
            var x = i * w, top_ = y(v[i])
            c.fillRect(x, top_, Math.max(1, w - (w > 3 ? 1 : 0)), height - top_)
        }
    }
}
