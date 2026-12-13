import QtQuick
import QtQuick.Window
import Huginn.Tempo 1.0

// Tempo's sound editor: one recording on its own, edited a selection at a time (what Audacity is for). The
// recording runs across the middle on a deep pane: a ruler, the waveform (or its spectrogram, or both), its labels,
// and all of it small underneath to find your way. The transport sits in the top row as it does for a song. Below,
// the bench: Check (what the recording needs, each with its fix, and Clean Up Voice in one go), then the effects by
// kind, labels and recipes. Select with the mouse (double-click a word to select it), draw a box on the spectrogram
// to quieten just those frequencies, or zoom right in and draw the samples.
Item {
    id: edv
    objectName: "soundEditor"
    readonly property var ed: Backend.editor
    readonly property var host: Window.window
    readonly property int down: host && host.rowDown !== undefined ? host.rowDown : 0      // the top row was too full, and the transport has its own
    readonly property real transportWidth: transport.width + 12 + (ed.recording ? 0 : recLevel.width + tRow.spacing)   // (with the level recording shows, so nothing jumps when it starts)
    property string tool: "select"                 // select | box | draw
    property string mode: "wave"                   // wave | spectrum | both
    property string tab: "check"                   // check | clean | volume | tone | time | space | make | labels | recipes
    property string fxId: "noise"
    property var params: ({})
    property string sheet: host && host.edSheet !== undefined ? host.edSheet : ""
    property var batchFiles: []
    property string batchRecipe: "podcast"
    property string batchKind: "same"
    property string voiceFor: ed.use                       // (music too: it was quietly cleaned up for a podcast instead)
    property string voiceHow: "normal"
    property string expKind: "wav"
    property string expWhat: "all"
    property int expBits: 24
    property int expRate: 0
    property int expCh: 0
    readonly property color hot: Theme.t.accent
    readonly property color lcd: "#FF9F5A"
    readonly property color waveInk: Theme.t.dark ? "#FF9450" : "#D9622A"
    readonly property color waveSoft: Theme.t.dark ? "#FFC9A0" : "#F0A576"
    readonly property real span: Math.max(1, ed.viewEnd - ed.viewStart)
    readonly property bool hasSel: ed.selB > ed.selA
    function setSheet(s) { if (host && host.edSheet !== undefined) host.edSheet = s }
    function xOf(f) { return (f - ed.viewStart) / span * wave.width }
    function frameAt(x) { return ed.viewStart + x / Math.max(1, wave.width) * span }
    function pick(fid) {
        fxId = fid
        var d = ed.defaults(fid), p = {}
        for (var k in d) p[k] = d[k]
        params = p
    }
    function setParam(k, v) { var p = {}; for (var q in params) p[q] = params[q]; p[k] = v; params = p }
    function shown(p, v) {
        if (v === undefined || v === null) v = p["default"]
        if (p.choices) { for (var i = 0; i < p.choices.length; i++) if (String(p.choices[i][0]) === String(v)) return p.choices[i][1]; return String(v) }
        if (p.toggle) return v ? "On" : "Off"
        var n = Number(v), t = Math.abs(n) >= 100 ? n.toFixed(0) : Math.abs(n) >= 10 ? n.toFixed(1) : n.toFixed(2)
        if (p.step >= 1) t = n.toFixed(0)
        return (p.unit === "dB" && n > 0 && p.min < 0 ? "+" : "") + t + (p.unit ? (p.unit.charAt(0) === ":" || p.unit === "%" ? "" : " ") + p.unit : "")
    }
    function frac(p, v) { if (p.log) return Math.log(Math.max(p.min, v) / p.min) / Math.log(p.max / p.min); return (v - p.min) / Math.max(1e-9, p.max - p.min) }
    function unfrac(p, f) {
        var v = p.log ? p.min * Math.pow(p.max / p.min, f) : p.min + f * (p.max - p.min)
        var st = p.step || 0.01
        return Math.round(v / st) * st
    }
    function tickStep(px) {
        var want = span / sr() / Math.max(1, px / 95)
        var steps = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
        for (var i = 0; i < steps.length; i++) if (steps[i] >= want) return steps[i]
        return 7200
    }
    function sr() { return 48000 }
    function stamp(sec, step) {
        var m = Math.floor(sec / 60), s = sec - m * 60
        var digits = step < 0.01 ? 3 : step < 0.1 ? 2 : step < 1 ? 1 : 0
        var ss = s.toFixed(digits)
        if (s < 10) ss = "0" + ss
        return m + ":" + ss
    }
    Component.onCompleted: pick("noise")
    // a kind of effect picked: its first, unless the one chosen is one of them
    onTabChanged: { var g = ed.groups.filter(function (x) { return x.id === edv.tab })[0]
        if (g && g.fx.map(function (f) { return f.id }).indexOf(edv.fxId) < 0) edv.pick(g.fx[0].id) }
    Connections { target: ed; function onSaid(m, bad) { edToast.say(m, bad) } }
    component Heading: Label { font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
    // one band of the Graphic EQ: a slider standing up, −12 to +12 dB in half-decibel steps, 0 across the middle.
    // Tab reaches it; Up and Down move it half a decibel (Page Up and Down 3), Home and End to its ends, 0 or a
    // double-click back to flat; a screen reader hears it as a slider called by its frequency, with its value.
    component Fader: Item {
        id: fd
        property string name: ""
        property real value: 0
        readonly property real minimumValue: -12
        readonly property real maximumValue: 12
        readonly property real stepSize: 0.5
        signal moved(real v)
        width: 22
        readonly property real travel: Math.max(1, height - 14)
        function yOf(v) { return 7 + (fd.maximumValue - v) / (fd.maximumValue - fd.minimumValue) * travel }
        function set(v) { fd.moved(Math.max(fd.minimumValue, Math.min(fd.maximumValue, Math.round(v / fd.stepSize) * fd.stepSize))) }
        Rectangle { x: (fd.width - width) / 2; y: 7; width: 6; height: fd.travel; radius: 3; color: Theme.t.capsule; border.width: 1; border.color: Theme.t.capsule_border }
        Rectangle { x: 2; y: fd.yOf(0); width: fd.width - 4; height: 1; color: Theme.t.islandLine }
        Rectangle { x: (fd.width - width) / 2; width: 6; radius: 3; color: edv.hot
            y: Math.min(fd.yOf(0), fd.yOf(fd.value)); height: Math.abs(fd.yOf(fd.value) - fd.yOf(0)) }
        Rectangle { x: (fd.width - width) / 2; y: fd.yOf(fd.value) - 7; width: 14; height: 14; radius: 7; color: Theme.t.text
            border.width: fd.activeFocus ? 2 : 1; border.color: fd.activeFocus ? Theme.t.accent : Theme.t.group }
        MouseArea { anchors.fill: parent; anchors.margins: -4
            function at(my) { fd.forceActiveFocus(); fd.set(fd.maximumValue - (my - 4 - 7) / fd.travel * (fd.maximumValue - fd.minimumValue)) }
            onPressed: function (e) { at(e.y) } onPositionChanged: function (e) { if (pressed) at(e.y) } onDoubleClicked: fd.set(0) }
        activeFocusOnTab: true
        Accessible.role: Accessible.Slider
        Accessible.name: name
        Accessible.description: (value > 0 ? "+" : "") + value.toFixed(1) + " dB"
        Accessible.focusable: true
        Accessible.onIncreaseAction: fd.set(fd.value + fd.stepSize)
        Accessible.onDecreaseAction: fd.set(fd.value - fd.stepSize)
        Keys.onShortcutOverride: function (e) {
            e.accepted = [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End,
                          Qt.Key_0].indexOf(e.key) >= 0 && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))
        }
        Keys.onPressed: function (e) {
            if (e.modifiers & (Qt.ControlModifier | Qt.AltModifier)) return
            if (e.key === Qt.Key_Up || e.key === Qt.Key_Right) fd.set(fd.value + fd.stepSize)
            else if (e.key === Qt.Key_Down || e.key === Qt.Key_Left) fd.set(fd.value - fd.stepSize)
            else if (e.key === Qt.Key_PageUp) fd.set(fd.value + 3)
            else if (e.key === Qt.Key_PageDown) fd.set(fd.value - 3)
            else if (e.key === Qt.Key_Home) fd.set(fd.minimumValue)
            else if (e.key === Qt.Key_End) fd.set(fd.maximumValue)
            else if (e.key === Qt.Key_0) fd.set(0)
            else return
            e.accepted = true
        }
    }
    // the Graphic EQ's presets: one picked sets all ten bands; it reads as chosen while the bands still match it
    function geqPreset(pr) { var p = {}; for (var q in params) p[q] = params[q]; for (var k in pr.gains) p[k] = pr.gains[k]; params = p }
    function geqIs(pr) { for (var k in pr.gains) if (Math.abs(Number(params[k] !== undefined ? params[k] : 0) - pr.gains[k]) > 0.01) return false; return true }

    // ================================================================ keys (the editor's own while it's showing)
    // (not while a label or recipe name is being typed: Space, R and Ctrl+A are the text's then)
    readonly property bool keys: visible && sheet === "" && !(host && host.typingText)
    Shortcut { enabled: edv.visible && edv.sheet !== "" && host && !host.editorCloseWorking; sequence: "Escape"; onActivated: edv.setSheet("") }
    Shortcut { enabled: edv.keys; sequence: "Space"; onActivated: ed.toggle() }
    Shortcut { enabled: edv.keys; sequence: "R"; onActivated: ed.recording ? ed.stopRecording() : ed.record() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.SelectAll]; onActivated: ed.selectAll() }
    Shortcut { enabled: edv.keys; sequence: "Escape"; onActivated: ed.playing ? ed.stop() : ed.selectNone() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Cut]; onActivated: ed.cut() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Copy]; onActivated: ed.copy() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Paste]; onActivated: ed.paste() }
    Shortcut { enabled: edv.keys; sequences: ["Delete", "Backspace"]; onActivated: ed.deleteSelection() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+L"; onActivated: ed.silence() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+T"; onActivated: ed.trim() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+D"; onActivated: ed.duplicate() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+B"; onActivated: { ed.addLabel(""); edv.tab = "labels" } }
    Shortcut { enabled: edv.keys; sequences: ["Ctrl+1", "Ctrl+="]; onActivated: ed.zoomBy(0.5, ed.playing ? ed.playhead : -1) }
    Shortcut { enabled: edv.keys; sequences: ["Ctrl+3", "Ctrl+-"]; onActivated: ed.zoomBy(2, -1) }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+E"; onActivated: ed.zoomSelection() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+F"; onActivated: ed.zoomFit() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Undo]; onActivated: ed.undo() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Redo, "Ctrl+Shift+Z"]; onActivated: ed.redo() }
    Shortcut { enabled: edv.keys; sequence: "Ctrl+R"; onActivated: ed.repeatLast() }
    Shortcut { enabled: edv.keys; sequences: [StandardKey.Save]; onActivated: ed.save() }
    Shortcut { enabled: edv.keys; sequence: "Home"; onActivated: ed.setCursor(0) }
    Shortcut { enabled: edv.keys; sequence: "End"; onActivated: ed.setCursor(ed.length) }
    Shortcut { enabled: edv.keys; sequence: "Left"; onActivated: ed.nudge(-span / 50, false) }
    Shortcut { enabled: edv.keys; sequence: "Right"; onActivated: ed.nudge(span / 50, false) }
    Shortcut { enabled: edv.keys; sequence: "Shift+Left"; onActivated: ed.nudge(-span / 50, true) }
    Shortcut { enabled: edv.keys; sequence: "Shift+Right"; onActivated: ed.nudge(span / 50, true) }
    // a fixed small step whatever the zoom (10 ms): for trimming a selection's edge to the sample, nearly
    Shortcut { enabled: edv.keys; sequence: "Alt+Left"; onActivated: ed.nudge(-480, false) }
    Shortcut { enabled: edv.keys; sequence: "Alt+Right"; onActivated: ed.nudge(480, false) }
    Shortcut { enabled: edv.keys; sequence: "Alt+Shift+Left"; onActivated: ed.nudge(-480, true) }
    Shortcut { enabled: edv.keys; sequence: "Alt+Shift+Right"; onActivated: ed.nudge(480, true) }

    // a dropped sound opens here (when this one is saved)
    DropArea { anchors.fill: parent; keys: ["text/uri-list"]
        onDropped: function (d) { if (!d.hasUrls) return; if (ed.dirty) { edToast.say("Save or close this recording first.", true); return }
            var t = d.urls[0].toString(); if (t.indexOf("file://") === 0) ed.openFile(decodeURIComponent(t.slice(7))) } }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function (w) { w.accepted = true } }

    // ================================================================ the transport, in the top row
    Rectangle { id: transport; objectName: "edTransport"; z: 6; x: edv.down ? Math.max(12, (parent.width - width) / 2) : host ? Math.max(host.titleEnd + 12, Math.min((parent.width - width) / 2, host.toolStart - width - 12)) : 200
        y: 10 + edv.down; height: 50; width: tRow.width + 16; radius: 18; color: host ? host.topGlass : Theme.t.island; border.width: 1; border.color: host ? host.topGlassLine : Theme.t.islandLine
        Row { id: tRow; x: 8; anchors.verticalCenter: parent.verticalCenter; spacing: 4
            Seg { icon: "first"; tip: "To the start (Home)"; onClicked: ed.setCursor(0) }
            Seg { objectName: "edPlay"; icon: ed.playing ? "stop" : "play"; tip: ed.playing ? "Stop (Space)" : edv.hasSel ? "Play the selection (Space)" : "Play from the cursor (Space)"; on: ed.playing; onClicked: ed.toggle() }
            Pressable { objectName: "edRecord"; width: 30; height: 30; radius: 11; anchors.verticalCenter: parent.verticalCenter; color: ed.recording ? "#33E5484D" : hovered ? Theme.t.hover : "transparent"
                onClicked: ed.recording ? ed.stopRecording() : ed.record()
                Rectangle { anchors.centerIn: parent; width: ed.recording ? 11 : 13; height: width; radius: ed.recording ? 3 : width / 2; color: Theme.t.danger } }
            Seg { icon: "repeat"; tip: "Go round the selection"; on: ed.looping; onClicked: ed.looping = !ed.looping }
            Rectangle { width: 1; height: 26; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.islandLine }
            Column { anchors.verticalCenter: parent.verticalCenter; width: 196; leftPadding: 6
                Text { objectName: "edClock"; text: ed.recording ? "● " + (ed.recInfo.time || "0:00.0") : ed.timeText(ed.playing ? ed.playhead : ed.selA); color: ed.recording ? "#FF6B6B" : edv.lcd
                    font.pixelSize: 19; font.weight: Font.DemiBold; font.family: "monospace"; font.letterSpacing: 0.5 }
                Label { text: ed.recording ? (edv.hasSel ? "Recording over the selection" : "Recording into the cursor") : edv.hasSel ? (ed.selInfo.length + " s selected") : ed.info.about || ""; font.pixelSize: 10; secondary: true; width: 190; elide: Text.ElideRight } }
            Meter { id: recLevel; visible: ed.recording; width: 70; anchors.verticalCenter: parent.verticalCenter; value: Math.max(0, (ed.recInfo.db || -60) + 60) / 60; fill: (ed.recInfo.db || -60) > -3 ? Theme.t.danger : Theme.t.success || Theme.t.accent }
            Rectangle { width: 1; height: 26; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.islandLine }
            Seg { icon: "undo"; tip: ed.canUndo ? "Undo " + ed.undoName : "Nothing to undo"; enabled: ed.canUndo; opacity: enabled ? 1 : 0.4; onClicked: ed.undo() }
            Seg { icon: "redo"; tip: ed.canRedo ? "Redo " + ed.redoName : "Nothing to redo"; enabled: ed.canRedo; opacity: enabled ? 1 : 0.4; onClicked: ed.redo() } } }

    // work in the background: what, how far, and a way to stop it
    Rectangle { objectName: "edBusy"; visible: ed.busy !== ""; z: 20; anchors.horizontalCenter: parent.horizontalCenter; y: 68 + edv.down; height: 34; width: busyRow.width + 24; radius: 17
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        Row { id: busyRow; anchors.centerIn: parent; spacing: 10
            Label { anchors.verticalCenter: parent.verticalCenter; text: ed.busy + "…"; font.pixelSize: 12; font.weight: Font.DemiBold }
            Meter { anchors.verticalCenter: parent.verticalCenter; width: 120; value: ed.progress }
            Seg { anchors.verticalCenter: parent.verticalCenter; text: "Stop"; onClicked: ed.cancel() } } }

    // ================================================================ the recording
    Rectangle { id: pane; objectName: "edPane"; x: 12; y: 70 + edv.down; width: parent.width - 24; height: bench.y - 12 - y; radius: 16
        color: host ? host.deepGlass : "#111318"; border.width: 1; border.color: host ? host.glassLine : Theme.t.islandLine; clip: true
        // the tools, the view, and what the recording is
        Row { id: toolRow; x: 10; y: 8; height: 30; spacing: 4
            Seg { objectName: "toolSelect"; icon: "select"; tip: "Select (double-click a word to select it)"; on: edv.tool === "select"; onClicked: edv.tool = "select" }
            Seg { objectName: "toolBox"; icon: "crop"; tip: "Box: just some frequencies, on the spectrogram"; on: edv.tool === "box"; onClicked: { edv.tool = "box"; if (edv.mode === "wave") edv.mode = "both" } }
            Seg { objectName: "toolDraw"; icon: "pen"; tip: "Draw the samples (zoom right in)"; on: edv.tool === "draw"; onClicked: { edv.tool = "draw"; if (edv.mode === "spectrum") edv.mode = "wave" } }
            Rectangle { width: 1; height: 22; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.islandLine }
            Seg { icon: "cut"; tip: "Cut (Ctrl+X)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.cut() }
            Seg { icon: "copy"; tip: "Copy (Ctrl+C)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.copy() }
            Seg { icon: "paste"; tip: "Paste (Ctrl+V)"; enabled: ed.hasClip; opacity: enabled ? 1 : 0.4; onClicked: ed.paste() }
            Seg { icon: "trash"; tip: "Delete (Delete)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.deleteSelection() }
            Seg { text: "Trim"; tip: "Keep only the selection (Ctrl+T)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.trim() }
            Seg { text: "Silence"; tip: "The selection made silent (Ctrl+L)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.silence() }
            Seg { objectName: "addLabelBtn"; icon: "tag"; tip: "Add a label (Ctrl+B)"; onClicked: { ed.addLabel(""); edv.tab = "labels" } } }
        Label { anchors { verticalCenter: toolRow.verticalCenter; left: toolRow.right; leftMargin: 14; right: viewRow.left; rightMargin: 14 }
            horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; font.pixelSize: 11; secondary: true
            text: (ed.dirty ? "Edited  ·  " : "") + (ed.info.about || "") + (ed.region ? "  ·  from the song" : "") }
        Row { id: viewRow; anchors { right: parent.right; rightMargin: 10 } y: 8; height: 30; spacing: 4
            Seg { objectName: "viewWave"; icon: "wave"; tip: "Waveform"; on: edv.mode === "wave"; onClicked: { edv.mode = "wave"; if (edv.tool === "box") edv.tool = "select" } }
            Seg { objectName: "viewBoth"; icon: "split"; tip: "Waveform and spectrogram"; on: edv.mode === "both"; onClicked: edv.mode = "both" }
            Seg { objectName: "viewSpectrum"; icon: "spectrum"; tip: "Spectrogram: every frequency, how loud, over time"; on: edv.mode === "spectrum"; onClicked: { edv.mode = "spectrum"; if (edv.tool === "draw") edv.tool = "select" } }
            Rectangle { width: 1; height: 22; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.islandLine }
            Seg { icon: "zoomout"; tip: "Further away (Ctrl+−)"; onClicked: ed.zoomBy(2, -1) }
            Seg { icon: "zoom"; tip: "Closer (Ctrl+=)"; onClicked: ed.zoomBy(0.5, -1) }
            Seg { text: "Selection"; tip: "Zoom to the selection (Ctrl+E)"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.4; onClicked: ed.zoomSelection() }
            Seg { text: "All"; tip: "All of it (Ctrl+F)"; onClicked: ed.zoomFit() } }

        // the ruler: time along the top, clicked to put the cursor there
        Item { id: ruler; x: 0; y: 46; width: parent.width; height: 20; clip: true
            readonly property real step: edv.tickStep(width)
            readonly property int first: Math.floor(ed.viewStart / edv.sr() / step)
            Repeater { model: Math.min(200, Math.ceil(edv.span / edv.sr() / ruler.step) + 2)
                Item { required property int index
                    readonly property real sec: (ruler.first + index) * ruler.step
                    x: edv.xOf(sec * edv.sr()) + wave.x; width: 1; height: ruler.height; visible: sec >= 0
                    Rectangle { y: 12; width: 1; height: 8; color: Theme.t.islandLine }
                    Label { x: 4; y: 1; text: edv.stamp(parent.sec, ruler.step); font.pixelSize: 10; secondary: true } } }
            MouseArea { anchors.fill: parent; onPressed: function (m) { ed.setCursor(edv.frameAt(m.x - wave.x)) } } }

        // the waveform (and the spectrogram)
        WaveView { id: wave; objectName: "waveView"; x: 10; y: 68; width: parent.width - 20; height: parent.height - y - labelLane.height - over.height - 14
            editor: edv.ed; mode: edv.mode; waveColor: edv.waveInk; rmsColor: edv.waveSoft; lineColor: Theme.t.dark ? "#22FFFFFF" : "#22000000"
            // (for a screen reader: the recording; the window's keys select and move in it — Home, End, arrows, Shift+arrows)
            Accessible.role: Accessible.Graphic
            Accessible.name: "Recording"
            Accessible.description: "Home and End go to the start and end; the arrows move the cursor, with Shift they select; Ctrl+A selects it all"
            Rectangle { anchors.fill: parent; z: -1; radius: 8; color: Theme.t.dark ? "#06FFFFFF" : "#05000000" }
            // the stretches labels cover
            Repeater { model: ed.labels
                Rectangle { required property var modelData; visible: modelData.b > modelData.a; z: 1; x: edv.xOf(modelData.a); width: Math.max(1, edv.xOf(modelData.b) - x); y: 0; height: parent.height
                    color: Qt.alpha(edv.lcd, 0.06); border.width: 0 } }
            // the selection (in the spectrogram, only its frequencies)
            Rectangle { objectName: "edSelection"; visible: edv.hasSel; z: 2; x: edv.xOf(ed.selA); width: Math.max(1, edv.xOf(ed.selB) - x)
                readonly property bool boxed: ed.specHigh > 0 && wave.specHeight > 0
                y: boxed ? wave.yOfFreq(ed.specHigh) : 0; height: boxed ? Math.max(2, wave.yOfFreq(ed.specLow) - y) : parent.height
                color: Qt.alpha(edv.hot, boxed ? 0.18 : 0.2); border.width: boxed ? 1.5 : 0; border.color: edv.hot
                Rectangle { visible: !parent.boxed; width: 1.5; height: parent.height; color: edv.hot }
                Rectangle { visible: !parent.boxed; x: parent.width - 1.5; width: 1.5; height: parent.height; color: edv.hot } }
            Rectangle { objectName: "edCursor"; visible: !edv.hasSel && !ed.playing; z: 3; x: edv.xOf(ed.selA) - 0.75; width: 1.5; height: parent.height; color: edv.hot }
            Rectangle { objectName: "edPlayhead"; visible: ed.playing || ed.recording; z: 4; x: edv.xOf(ed.playhead) - 1; width: 2; height: parent.height; color: ed.recording ? Theme.t.danger : "#FFFFFF"; opacity: 0.9 }
            // the box, just made: quieten what's inside it
            Rectangle { objectName: "boxIsland"; visible: edv.hasSel && ed.specHigh > 0 && wave.specHeight > 0 && ed.busy === ""; z: 6
                x: Math.max(4, Math.min(parent.width - width - 4, edv.xOf(ed.selA))); y: Math.max(4, wave.yOfFreq(ed.specHigh) - height - 6)
                width: boxRow.width + 12; height: 36; radius: 14; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                Row { id: boxRow; anchors.centerIn: parent; spacing: 4
                    Label { anchors.verticalCenter: parent.verticalCenter; text: Math.round(ed.specLow) + "–" + Math.round(ed.specHigh) + " Hz"; font.pixelSize: 11; rightPadding: 4 }
                    Seg { text: "Quieter"; tip: "10 dB down, just there"; onClicked: ed.apply("spectral", { db: -10 }) }
                    Seg { text: "Much Quieter"; tip: "25 dB down"; onClicked: ed.apply("spectral", { db: -25 }) }
                    Seg { objectName: "boxRemove"; text: "Remove"; tip: "Gone (60 dB down)"; onClicked: ed.apply("spectral", { db: -60 }) }
                    Seg { icon: "play"; tip: "Hear it removed"; onClicked: ed.preview("spectral", { db: -60 }) } } }
            Label { visible: ed.length < 1 && !ed.recording; anchors.centerIn: parent; secondary: true; text: "Press Record (R) to record into it, or Open a recording." }
            MouseArea { id: waveMouse; anchors.fill: parent; z: 5; hoverEnabled: true; acceptedButtons: Qt.LeftButton
                cursorShape: edv.tool === "draw" ? Qt.CrossCursor : edv.tool === "box" ? Qt.CrossCursor : Qt.IBeamCursor
                property real f0: 0
                property real y0: 0
                property bool inSpec: false
                onPressed: function (m) {
                    var f = edv.frameAt(m.x)
                    f0 = f; y0 = m.y
                    inSpec = wave.specHeight > 0 && m.y >= wave.specTop
                    if (edv.tool === "draw") {
                        if (edv.span / wave.width > 0.6) { edToast.say("Zoom in until you can see the dots, then draw (Ctrl and the mouse wheel, or Ctrl+=).", false); return }
                        var v = wave.valueAt(m.y); ed.drawBegin(); ed.drawTo(f, v[1], v[0]); return }
                    if (edv.tool === "box" && inSpec) { ed.anchorAt(f); ed.selectBox(f, f, wave.freqAt(m.y), wave.freqAt(m.y)); return }
                    if (m.modifiers & Qt.ShiftModifier) ed.extendTo(f)
                    else { ed.anchorAt(f); ed.setCursor(f) } }
                onPositionChanged: function (m) {
                    if (!pressed) return
                    var f = edv.frameAt(m.x)
                    if (edv.tool === "draw") { var v = wave.valueAt(m.y); ed.drawTo(f, v[1], v[0]); return }
                    if (edv.tool === "box" && inSpec) { ed.selectBox(f0, f, wave.freqAt(y0), wave.freqAt(Math.max(wave.specTop, Math.min(wave.specTop + wave.specHeight, m.y)))); return }
                    ed.extendTo(f)
                    if (m.x > width - 8) ed.scrollBy(edv.span * 0.02); else if (m.x < 8) ed.scrollBy(-edv.span * 0.02) }
                onReleased: if (edv.tool === "draw") ed.drawEnd()
                onDoubleClicked: function (m) { if (edv.tool === "select") ed.selectSoundAt(edv.frameAt(m.x)) }
                onWheel: function (w) {
                    var d = w.angleDelta.y !== 0 ? w.angleDelta.y : w.angleDelta.x
                    if (w.modifiers & Qt.ControlModifier) ed.zoomBy(d > 0 ? 0.8 : 1.25, edv.frameAt(w.x))
                    else ed.scrollBy(-d / 120 * edv.span * 0.12) } } }
        // the spectrogram's frequencies, down its left side
        Repeater { model: wave.specHeight > 40 ? [100, 300, 1000, 3000, 8000, 16000] : []
            // (on a dark chip: the spectrogram's loudest colours are pale, and white on them couldn't be read)
            Rectangle { required property var modelData; z: 7; x: wave.x + 4; y: wave.y + wave.yOfFreq(modelData) - 8; width: fq.implicitWidth + 8; height: 16; radius: 5; color: "#B0000000"
                visible: y > wave.y + wave.specTop && y < wave.y + wave.specTop + wave.specHeight - 14
                Text { id: fq; anchors.centerIn: parent; text: parent.modelData >= 1000 ? (parent.modelData / 1000) + "k" : String(parent.modelData); font.pixelSize: 10; color: "#FFFFFF" } } }

        // labels: a tag at each, a line under what each covers
        Item { id: labelLane; objectName: "labelLane"; x: wave.x; y: wave.y + wave.height + 4; width: wave.width; height: 26; clip: true
            Repeater { model: ed.labels
                Item { required property var modelData; x: edv.xOf(modelData.a); width: Math.max(lbPill.width, edv.xOf(modelData.b) - x); height: 26
                    Rectangle { visible: modelData.b > modelData.a; y: 2; width: Math.max(2, edv.xOf(modelData.b) - edv.xOf(modelData.a)); height: 2; radius: 1; color: edv.lcd; opacity: 0.8 }
                    Pressable { id: lbPill; y: 7; height: 18; width: lbText.width + 14; radius: 9; color: hovered ? Qt.alpha(edv.lcd, 0.35) : Qt.alpha(edv.lcd, 0.2)
                        onClicked: ed.pickLabel(modelData.id)
                        onDoubleClicked: edv.tab = "labels"
                        Label { id: lbText; anchors.centerIn: parent; text: modelData.text || "Label"; font.pixelSize: 10; font.weight: Font.DemiBold } } } } }
        // all of it, small: drag the frame to look elsewhere
        Item { id: over; objectName: "overview"; x: wave.x; y: labelLane.y + labelLane.height + 2; width: wave.width; height: 30
            WaveView { anchors.fill: parent; editor: edv.ed; mode: "overview"; waveColor: Qt.alpha(edv.waveInk, 0.55); rmsColor: Qt.alpha(edv.waveSoft, 0.55); lineColor: "transparent" }
            Rectangle { readonly property real n: Math.max(1, ed.length)
                x: Math.max(0, ed.viewStart / n * parent.width); width: Math.max(6, Math.min(parent.width, ed.viewEnd / n * parent.width) - x); height: parent.height; radius: 6
                color: Qt.alpha(edv.hot, 0.12); border.width: 1; border.color: Qt.alpha(edv.hot, 0.7) }
            MouseArea { anchors.fill: parent
                function go(mx) { var f = mx / width * Math.max(1, ed.length); ed.setView(f - edv.span / 2, f + edv.span / 2) }
                onPressed: function (m) { go(m.x) } onPositionChanged: function (m) { if (pressed) go(m.x) } } } }

    // ================================================================ the bench
    Rectangle { id: bench; objectName: "edBench"; x: 12; width: parent.width - 24; height: Math.max(250, Math.min(320, parent.height * 0.38)); y: parent.height - height - 12; radius: 16
        color: host ? host.glass : Theme.t.island; border.width: 1; border.color: host ? host.glassLine : Theme.t.islandLine
        Row { id: tabs; x: 12; y: 10; height: 30; spacing: 3
            Repeater { model: [["check", "Check"], ["clean", "Clean Up"], ["volume", "Volume"], ["tone", "Tone"], ["time", "Time & Pitch"], ["space", "Space"], ["make", "Make"], ["labels", "Labels"], ["recipes", "Recipes"]]
                Seg { required property var modelData; objectName: "tab-" + modelData[0]; text: modelData[1]; on: edv.tab === modelData[0]; onClicked: edv.tab = modelData[0] } } }
        Label { anchors { right: parent.right; rightMargin: 16; verticalCenter: tabs.verticalCenter } font.pixelSize: 11; secondary: true
            text: edv.tab === "labels" || edv.tab === "recipes" || edv.tab === "check" ? "" : edv.tab === "make" ? (edv.hasSel ? "Replaces the selection" : "Goes in at the cursor")
                  : edv.hasSel ? "On the selection (" + ed.selInfo.length + " s)" : "On all of it (nothing is selected)" }

        // ---- Check: what the recording needs
        Item { objectName: "checkPane"; visible: edv.tab === "check"; x: 12; y: 50; width: parent.width - 24; height: parent.height - 60
            Grid { id: tiles; columns: 2; spacing: 8; width: 300
                Repeater { model: ed.report.tiles || []
                    Rectangle { required property var modelData; width: 146; height: 66; radius: 12; color: Theme.t.dark ? "#10FFFFFF" : "#0A000000"; border.width: 1; border.color: Theme.t.islandLine
                        Column { x: 12; y: 8; spacing: 1
                            Label { text: modelData.name.toUpperCase(); font.pixelSize: 9; font.weight: Font.Bold; font.letterSpacing: 1; secondary: true }
                            Row { spacing: 4
                                Text { id: tileVal; text: modelData.value; color: edv.lcd; font.pixelSize: 20; font.weight: Font.DemiBold; font.family: "monospace" }
                                Label { anchors.baseline: tileVal.baseline; text: modelData.unit; font.pixelSize: 10; secondary: true } }
                            Label { text: modelData.goal ? "goal " + modelData.goal : ""; font.pixelSize: 9; secondary: true } } } } }
            Label { visible: !(ed.report.tiles || []).length; y: 20; width: 300; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                text: ed.checking ? "Listening to the recording…" : "Open or record something, and Tempo listens for what it needs." }
            // the selection measured on its own (its peak, its loudness): the whole recording when nothing's selected
            Column { objectName: "measureBox"; visible: (ed.report.tiles || []).length > 0; y: tiles.height + 12; width: 300; spacing: 4
                Row { height: 28; Seg { objectName: "measureGo"; text: edv.hasSel ? "Measure the Selection" : "Measure It All"; onClicked: ed.measureSelection() } }
                Label { visible: ed.measure.peak !== undefined; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11
                    text: ed.measure.peak === undefined ? "" : (ed.measure.whole ? "All of it" : ed.measure.seconds.toFixed(1) + " s selected") + ": peak " + ed.measure.peak + " dB, average " + ed.measure.rms
                          + " dB" + (ed.measure.lufs !== null && ed.measure.lufs !== undefined ? ", " + ed.measure.lufs + " LUFS" : " (too short for a loudness)") } }
            // what it found, each with its fix
            Flickable { x: 320; width: parent.width - 320 - 300; height: parent.height - 10; clip: true; contentHeight: findings.height
                boundsBehavior: Flickable.StopAtBounds   // (every finding the check made: the list scrolls when there are many)
            Column { id: findings; objectName: "findings"; width: parent.width; spacing: 4
                Row { spacing: 8; height: 24
                    Heading { anchors.verticalCenter: parent.verticalCenter; text: "IT'S FOR" }
                    Repeater { model: ed.uses
                        Seg { required property var modelData; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; on: ed.use === modelData[0]; onClicked: ed.setUse(modelData[0]) } } }
                Label { visible: !!ed.report.stale || ed.checking; text: ed.checking ? "Listening…" : "The recording has changed since it was checked."; font.pixelSize: 10; secondary: true }
                Repeater { model: ed.report.findings || []
                    Rectangle { required property var modelData; width: findings.width; height: 46; radius: 10; color: Theme.t.dark ? "#0AFFFFFF" : "#06000000"
                        Rectangle { x: 12; anchors.verticalCenter: parent.verticalCenter; width: 8; height: 8; radius: 4
                            color: modelData.severity === "fix" ? "#F5A524" : modelData.severity === "good" ? "#4CC38A" : Theme.t.text_secondary }
                        Column { x: 30; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 150
                            Label { text: modelData.title; font.pixelSize: 12; font.weight: Font.DemiBold; width: parent.width; elide: Text.ElideRight }
                            Label { text: modelData.detail; font.pixelSize: 10; secondary: true; width: parent.width; elide: Text.ElideRight } }
                        Seg { visible: modelData.fx !== ""; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                            text: modelData.fx === "mono" ? "Make Mono" : modelData.fx === "pauses" ? "Shorten" : "Fix"; primary: modelData.severity === "fix"
                            objectName: "fix-" + modelData.id; onClicked: ed.fix(modelData.id) } } } } }
            // all of it in one go
            Rectangle { objectName: "voiceCard"; x: parent.width - 290; width: 290; height: parent.height; radius: 14; color: Qt.alpha(edv.hot, Theme.t.dark ? 0.1 : 0.07); border.width: 1; border.color: Qt.alpha(edv.hot, 0.35)
                Column { x: 14; y: 12; width: parent.width - 28; spacing: 7
                    Row { spacing: 8
                        Glyph { name: "sparkle"; size: 18; ink: edv.hot; anchors.verticalCenter: parent.verticalCenter }
                        Label { text: "Clean Up Voice"; font.pixelSize: 15; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: "Rumble and hum out, the noise lowered as far as it needs, clicks fixed, esses softened, and the loudness set. On " + (edv.hasSel ? "the selection." : "all of it.") }
                    Flow { width: parent.width; spacing: 4
                        Repeater { model: [["podcast", "Podcast"], ["video", "Video"], ["audiobook", "Audiobook"], ["broadcast", "Radio and TV"], ["music", "Music"], ["keep", "Keep Its Level"]]
                            Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: edv.voiceFor === modelData[0]; onClicked: edv.voiceFor = modelData[0] } } }
                    Row { spacing: 4
                        Repeater { model: [["light", "Light"], ["normal", "Normal"], ["strong", "Strong"]]
                            Seg { required property var modelData; text: modelData[1]; on: edv.voiceHow === modelData[0]; onClicked: edv.voiceHow = modelData[0] } } }
                    Row { spacing: 6
                        Btn { objectName: "voiceGo"; primary: true; text: "Clean Up"; enabled: ed.busy === "" && ed.length > 0; opacity: enabled ? 1 : 0.45; onClicked: ed.apply("voice", { target: edv.voiceFor, strength: edv.voiceHow }) }
                        Btn { text: "Preview"; enabled: ed.busy === "" && ed.length > 0; opacity: enabled ? 1 : 0.45; onClicked: ed.preview("voice", { target: edv.voiceFor, strength: edv.voiceHow }) } } } } }

        // ---- the effects of a kind: the list, and the one chosen
        Item { id: fxPane; objectName: "fxPane"; visible: ["clean", "volume", "tone", "time", "space", "make"].indexOf(edv.tab) >= 0; x: 12; y: 50; width: parent.width - 24; height: parent.height - 60
            readonly property var group: ed.groups.filter(function (g) { return g.id === edv.tab })[0] || ({ fx: [] })
            readonly property var fx: ed.effect(edv.fxId)
            Flickable { id: fxList; width: 250; height: parent.height; contentHeight: fxCol.height; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: fxCol; width: parent.width; spacing: 2
                    Repeater { model: fxPane.group.fx
                        Pressable { required property var modelData; objectName: "fx-" + modelData.id; width: fxCol.width; height: 32; radius: 9
                            color: edv.fxId === modelData.id ? Qt.alpha(edv.hot, 0.22) : hovered ? Theme.t.hover : "transparent"
                            onClicked: edv.pick(modelData.id)
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: modelData.icon; size: 16; ink: edv.fxId === modelData.id ? edv.hot : Theme.t.icon }
                            Label { x: 36; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12; font.weight: edv.fxId === modelData.id ? Font.DemiBold : Font.Normal } } } } }
            Rectangle { x: 262; width: 1; height: parent.height; color: Theme.t.islandLine }
            Item { id: fxPanel; objectName: "fxPanel"; x: 280; width: parent.width - 280; height: parent.height
                readonly property var fx: fxPane.fx
                Label { id: fxName; text: fxPanel.fx.name || ""; font.pixelSize: 16; font.weight: Font.DemiBold }
                Label { id: fxAbout; y: 24; width: Math.min(parent.width, 760); wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true; text: fxPanel.fx.about || "" }
                readonly property bool bands: (fx.bands || []).length > 0     // the Graphic EQ: its own layout below
                Flow { id: knobs; visible: !fxPanel.bands; y: fxAbout.y + fxAbout.height + 12; width: parent.width; spacing: 18
                    Repeater { model: fxPanel.fx.params || []
                        Column { id: knob; required property var modelData; width: modelData.choices ? Math.max(220, modelData.choices.length * 74) : 210; spacing: 5
                            readonly property var val: edv.params[modelData.key] !== undefined ? edv.params[modelData.key] : modelData["default"]
                            Label { text: modelData.name + (modelData.choices || modelData.toggle ? "" : "   " + edv.shown(modelData, parent.val)); font.pixelSize: 11; font.weight: Font.Medium }
                            Meter { visible: !modelData.choices && !modelData.toggle; width: 200; interactive: true; value: edv.frac(modelData, parent.val)
                                onMoved: function (v) { edv.setParam(modelData.key, edv.unfrac(modelData, v)) } }
                            Toggle { visible: !!modelData.toggle; on: !!parent.val; onToggled: function (v) { edv.setParam(modelData.key, v) } }
                            Row { visible: !!modelData.choices; spacing: 3
                                Repeater { model: modelData.choices || []
                                    Seg { required property var modelData; text: modelData[1]; on: String(knob.val) === String(modelData[0])
                                        onClicked: edv.setParam(knob.modelData.key, modelData[0]) } } }
                            Label { visible: !!modelData.about; text: modelData.about || ""; font.pixelSize: 9; secondary: true } } } }
                // Keep the EQ controls clear of the effect actions when the bench is narrow or short.
                Flickable { id: geq; objectName: "geqPanel"; visible: fxPanel.bands; y: knobs.y; width: parent.width
                    height: Math.max(0, effectActions.y - y - 8); contentHeight: eqLayout.height + 8
                    clip: true; boundsBehavior: Flickable.StopAtBounds; flickableDirection: Flickable.VerticalFlick
                    readonly property var outSpec: (fxPanel.fx.params || []).filter(function (p) { return p.key === "gain" })[0]
                                                   || ({ key: "gain", name: "Then louder or quieter by", min: -12, max: 12, step: 0.5, unit: "dB", "default": 0 })
                    Connections {
                        target: edv.host
                        enabled: geq.visible
                        function onActiveFocusItemChanged() {
                            var item = edv.host.activeFocusItem
                            for (var node = item; node; node = node.parent) {
                                if (node !== geq.contentItem) continue
                                var top = item.mapToItem(geq.contentItem, 0, 0).y - 4
                                var bottom = top + item.height + 8
                                var y = Math.max(bottom - geq.height, Math.min(geq.contentY, top))
                                geq.contentY = Math.max(0, Math.min(y, geq.contentHeight - geq.height))
                                break
                            }
                        }
                    }
                    onVisibleChanged: if (visible) contentY = 0
                    Flow { id: eqLayout; x: 4; y: 4; width: geq.width - 20; spacing: 12
                        readonly property bool sideBySide: width >= 740
                        Grid { id: faders; columns: width >= 480 ? 10 : 5; spacing: 4
                            width: eqLayout.sideBySide ? Math.min(540, eqLayout.width - 260) : eqLayout.width
                            Repeater { model: fxPanel.bands ? fxPanel.fx.bands : []
                                Item { id: band; required property var modelData
                                    width: (faders.width - (faders.columns - 1) * faders.spacing) / faders.columns; height: Math.max(74, Math.min(112, geq.height - 8))
                                    readonly property real val: edv.params[modelData.key] !== undefined ? Number(edv.params[modelData.key]) : 0
                                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 10; font.family: Theme.t.fontMono
                                        text: (band.val > 0 ? "+" : "") + band.val.toFixed(1) + " dB"; font.weight: Math.abs(band.val) > 0.01 ? Font.DemiBold : Font.Normal }
                                    Fader { objectName: "geq-" + band.modelData.key; anchors.horizontalCenter: parent.horizontalCenter
                                        y: 18; height: parent.height - 38
                                        name: band.modelData.name; value: band.val; onMoved: function (v) { edv.setParam(band.modelData.key, v) } }
                                    Label { width: parent.width; y: parent.height - 16; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 10; secondary: true
                                        text: band.modelData.name } } } }
                        Column { width: eqLayout.sideBySide ? eqLayout.width - faders.width - eqLayout.spacing : eqLayout.width; spacing: 6
                            Label { text: "Preset"; font.pixelSize: 11; font.weight: Font.Medium }
                            Flow { width: parent.width; spacing: 6
                                Repeater { model: fxPanel.bands ? fxPanel.fx.presets : []
                                    Seg { required property var modelData; objectName: "geqPreset-" + modelData.id; text: modelData.name; on: edv.geqIs(modelData)
                                        onClicked: edv.geqPreset(modelData) } } }
                            Label { readonly property var val: edv.params.gain !== undefined ? edv.params.gain : 0
                                text: "Output gain   " + edv.shown(geq.outSpec, val); font.pixelSize: 11; font.weight: Font.Medium }
                            Meter { objectName: "geqGain"; width: Math.min(200, parent.width); interactive: true; name: "Output gain"
                                value: edv.frac(geq.outSpec, edv.params.gain !== undefined ? edv.params.gain : 0)
                                valueText: edv.shown(geq.outSpec, edv.params.gain !== undefined ? edv.params.gain : 0)
                                function step(by) {
                                    var delta = 100 * by * geq.outSpec.step / (geq.outSpec.max - geq.outSpec.min)
                                    moved(Math.max(0, Math.min(1, frac + delta)))
                                }
                                onMoved: function (v) { edv.setParam("gain", edv.unfrac(geq.outSpec, v)) } }
                            Row { width: parent.width; spacing: 8
                                Toggle { id: geqFit; objectName: "geqFit"; name: "Lower the volume so it doesn't clip"
                                    on: edv.params.fit !== undefined ? !!edv.params.fit : true
                                    onToggled: function (v) { edv.setParam("fit", v) } }
                                Label { width: parent.width - geqFit.width - parent.spacing; anchors.verticalCenter: parent.verticalCenter
                                    text: geqFit.name; wrapMode: Text.WordWrap; font.pixelSize: 11 } } } } }
                ScrollRail { flick: geq; visible: geq.visible && needed }
                Row { id: effectActions; anchors.bottom: parent.bottom; spacing: 8
                    Btn { objectName: "fxApply"; primary: true; text: fxPanel.fx.make ? "Make It" : "Apply"; enabled: ed.busy === "" && (ed.length > 0 || fxPanel.fx.make); opacity: enabled ? 1 : 0.45; onClicked: ed.apply(edv.fxId, edv.params) }
                    Btn { objectName: "fxPreview"; text: "Preview"; enabled: ed.busy === "" && ed.length > 0; opacity: enabled ? 1 : 0.45; onClicked: ed.preview(edv.fxId, edv.params) }
                    Btn { visible: edv.fxId === "noise"; objectName: "learnNoise"; text: ed.noiseLearned ? "Learn It Again" : "Learn the Noise"; enabled: edv.hasSel; opacity: enabled ? 1 : 0.45; onClicked: { ed.learnNoise(); edv.setParam("profile", "learned") } }
                    Btn { objectName: "fxReset"; text: "Reset"; onClicked: edv.pick(edv.fxId) }
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 10; secondary: true; leftPadding: 6
                        text: edv.fxId === "noise" ? (ed.noiseLearned ? "Noise learned: pick As Learned to use it." : "Tip: select a moment of noise alone, then Learn the Noise.")
                              : ed.lastEffect !== "" ? "Ctrl+R runs " + ed.lastEffect + " again." : "" } } } }

        // ---- labels
        Item { objectName: "labelsPane"; visible: edv.tab === "labels"; x: 12; y: 50; width: parent.width - 24; height: parent.height - 60
            ListView { id: labelList; width: parent.width - 300; height: parent.height; clip: true; spacing: 3; model: ed.labels
                delegate: Rectangle { required property var modelData; width: labelList.width; height: 36; radius: 9; color: Theme.t.dark ? "#0AFFFFFF" : "#06000000"
                    Label { x: 12; anchors.verticalCenter: parent.verticalCenter; width: 76; text: modelData.start; font.pixelSize: 11; font.family: "monospace"; color: edv.lcd }
                    TextBox { id: lbName; x: 92; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 92 - 150; text: modelData.text; placeholder: "Name it"
                        function keep() { if (lbName.text !== modelData.text) ed.renameLabel(modelData.id, lbName.text) }
                        onAccepted: keep()
                        Component.onCompleted: lbName.input.editingFinished.connect(keep) }
                    Label { anchors { right: parent.right; rightMargin: 74; verticalCenter: parent.verticalCenter } text: modelData.span > 0 ? modelData.span.toFixed(2) + " s" : "a spot"; font.pixelSize: 10; secondary: true }
                    Seg { anchors { right: parent.right; rightMargin: 38; verticalCenter: parent.verticalCenter } icon: "select"; tip: "Select it"; onClicked: ed.pickLabel(modelData.id) }
                    Seg { anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } icon: "x"; tip: "Remove the label"; onClicked: ed.removeLabel(modelData.id) } }
                Label { visible: labelList.count === 0; anchors.centerIn: parent; width: 420; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: "Labels mark spots and stretches: the start of each answer, each line of a voice-over. Select something and press Ctrl+B, or let Tempo label every stretch of sound." } }
            Column { x: parent.width - 284; width: 284; spacing: 8
                Btn { text: "Add a Label  (Ctrl+B)"; onClicked: ed.addLabel("") }
                Btn { objectName: "labelSounds"; text: "Label Every Stretch of Sound"; onClicked: ed.labelSounds(-42, 0.45) }
                Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: "One label for each stretch between pauses (on the selection, or all of it)." }
                Btn { objectName: "exportLabels"; text: "Save Each as Its Own File…"; enabled: ed.labels.some(function (l) { return l.b > l.a }); opacity: enabled ? 1 : 0.45; onClicked: { edv.expWhat = "labels"; edv.setSheet("export") } } } }

        // ---- recipes
        Item { objectName: "recipesPane"; visible: edv.tab === "recipes"; x: 12; y: 50; width: parent.width - 24; height: parent.height - 60
            ListView { id: recipeList; width: parent.width - 330; height: parent.height; clip: true; spacing: 4; model: ed.recipes
                delegate: Rectangle { required property var modelData; width: recipeList.width; height: 48; radius: 10; color: Theme.t.dark ? "#0AFFFFFF" : "#06000000"
                    Column { x: 14; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 330
                        Label { text: modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Label { text: modelData.about; font.pixelSize: 10; secondary: true; width: parent.width; elide: Text.ElideRight } }
                    Row { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } spacing: 4
                        Seg { visible: modelData.steps > 0; text: "Use on This"; onClicked: ed.runRecipe(modelData.id) }
                        Seg { objectName: "batch-" + modelData.id; text: "Use on Many Files…"; onClicked: { edv.batchRecipe = modelData.id; edv.setSheet("batch") } }
                        Seg { visible: modelData.own; icon: "trash"; tip: "Delete the recipe"; onClicked: ed.deleteRecipe(modelData.id) } } } }
            Column { x: parent.width - 314; width: 314; spacing: 7
                Heading { text: "YOUR STEPS ON THIS RECORDING" }
                Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11
                    text: ed.steps.length ? ed.steps.map(function (s, i) { return (i + 1) + ". " + s.name }).join("\n") : "None yet. The effects you use are kept in order, to save as a recipe and use again." }
                TextBox { id: recipeName; width: parent.width; placeholder: "Name the recipe" }
                Btn { objectName: "saveRecipe"; text: "Save as a Recipe"; enabled: ed.steps.length > 0; opacity: enabled ? 1 : 0.45; onClicked: { ed.saveRecipe(recipeName.text); recipeName.text = "" } } } } }

    // ================================================================ sheets: export, batch, closing
    Item { anchors.fill: parent; z: 40; visible: edv.sheet !== ""
        Rectangle { anchors.fill: parent; radius: host ? host.r : 14; color: Theme.t.scrim || "#66000000"; MouseArea { anchors.fill: parent; onClicked: if (!ed.batch.running && !host.editorCloseWorking) edv.setSheet("") } }
        Rectangle { objectName: "edSheet"; anchors.centerIn: parent; width: edv.sheet === "batch" ? 720 : 560; height: edv.sheet === "close" ? closeDetails.height + 120 : edv.sheet === "batch" ? Math.min(parent.height - 60, 560) : 420; radius: 18
            color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            MouseArea { anchors.fill: parent }
            Label { x: 24; y: 20; font.pixelSize: 18; font.weight: Font.DemiBold
                text: edv.sheet === "export" ? "Save a copy" : edv.sheet === "batch" ? "Use a recipe on many files" : ed.region ? "Keep the changes in the song?" : "Save the changes to " + ed.name + "?" }
            // ---- export
            Column { visible: edv.sheet === "export"; x: 24; y: 60; width: parent.width - 48; spacing: 10
                TextBox { id: expName; width: 320; placeholder: ed.name; text: ed.name }
                Row { spacing: 4
                    Repeater { model: [["all", "All of It"], ["selection", "The Selection"], ["labels", "Each Label"]]
                        Seg { required property var modelData; text: modelData[1]; on: edv.expWhat === modelData[0]; onClicked: edv.expWhat = modelData[0] } } }
                Heading { text: "FORMAT" }
                Row { spacing: 4
                    Repeater { model: [["wav", "WAV"], ["flac", "FLAC"], ["mp3", "MP3"], ["m4a", "AAC"], ["ogg", "Ogg"], ["opus", "Opus"]]
                        Seg { required property var modelData; objectName: "exp-" + modelData[0]; text: modelData[1]; on: edv.expKind === modelData[0]; onClicked: edv.expKind = modelData[0] } } }
                Row { spacing: 4; visible: edv.expKind === "wav" || edv.expKind === "flac"
                    Repeater { model: [[16, "16-bit"], [24, "24-bit"]].concat(edv.expKind === "wav" ? [[32, "32-bit float"]] : [])
                        Seg { required property var modelData; text: modelData[1]; on: edv.expBits === modelData[0]; onClicked: edv.expBits = modelData[0] } } }
                Row { spacing: 4; visible: edv.expKind !== "opus"
                    Repeater { model: [[0, "Its Own Rate (" + ((ed.info.rate || 48000) / 1000) + " kHz)"], [44100, "44.1 kHz"], [48000, "48 kHz"]]
                        Seg { required property var modelData; text: modelData[1]; on: edv.expRate === modelData[0]; onClicked: edv.expRate = modelData[0] } } }
                Row { spacing: 4
                    Repeater { model: [[0, "As It Is"], [1, "Mono"], [2, "Stereo"]]
                        Seg { required property var modelData; text: modelData[1]; on: edv.expCh === modelData[0]; onClicked: edv.expCh = modelData[0] } } }
                Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                    text: "Saved " + (ed.info.folder ? "beside the original, in " + ed.info.folder.split("/").pop() : "in Music/Tempo Exports") + ", never over another file." } }
            // ---- batch
            Column { visible: edv.sheet === "batch"; x: 24; y: 60; width: parent.width - 48; spacing: 10
                Row { spacing: 8
                    Btn { objectName: "batchPick"; text: edv.batchFiles.length ? edv.batchFiles.length + " files chosen" : "Choose the Files…"; enabled: !ed.batch.running
                        onClicked: Picker.openMany("Files to clean up", [["Sounds", "*.wav *.flac *.mp3 *.ogg *.oga *.opus *.m4a *.aac *.aif *.aiff *.WAV *.MP3 *.FLAC"]], function (p) { if (p.length) edv.batchFiles = p }) }
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 10; secondary: true; text: "Each is saved into a Cleaned folder beside it; the originals are left alone." } }
                Heading { text: "RECIPE" }
                Flow { width: parent.width; spacing: 4
                    Repeater { model: ed.recipes
                        Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData.name; on: edv.batchRecipe === modelData.id; onClicked: edv.batchRecipe = modelData.id } } }
                Heading { text: "SAVE AS" }
                Row { spacing: 4
                    Repeater { model: [["same", "Same as Each"], ["wav", "WAV"], ["flac", "FLAC"], ["mp3", "MP3"], ["m4a", "AAC"]]
                        Seg { required property var modelData; text: modelData[1]; on: edv.batchKind === modelData[0]; onClicked: edv.batchKind = modelData[0] } } }
                Meter { visible: ed.batch.running || (ed.batch.results || []).length > 0; width: parent.width; value: ed.batch.frac || 0 }
                ListView { id: batchList; width: parent.width; height: Math.max(0, Math.min(150, count * 26)); clip: true; model: ed.batch.results || []
                    delegate: Row { required property var modelData; spacing: 8; height: 26
                        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 8; height: 8; radius: 4; color: modelData.ok ? Theme.t.success || Theme.t.accent : Theme.t.danger }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 11; font.weight: Font.DemiBold; width: 200; elide: Text.ElideRight }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: modelData.said; font.pixelSize: 10; secondary: true; width: batchList.width - 220; elide: Text.ElideRight } } } }
            // ---- closing with changes
            Label { id: closeDetails; visible: edv.sheet === "close"; x: 24; y: 54; width: parent.width - 48; wrapMode: Text.Wrap; secondary: true; font.pixelSize: 12
                text: host ? (host.editorCloseWorking ? ed.busy + "…\n" : "Tempo will keep a backup here.\n") + host.editorBackupPath : "" }
            Row { anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 8
                Btn { objectName: "editorDontSave"; visible: edv.sheet === "close"; enabled: host && !host.editorCloseWorking
                    text: "Don't Save"; danger: true; onClicked: host.confirmEditorClose(false) }
                Btn { objectName: "editorSheetCancel"; enabled: host && !host.editorCloseWorking
                    text: edv.sheet === "batch" && ed.batch.running ? "Stop" : edv.sheet === "batch" && (ed.batch.results || []).length ? "Done" : "Cancel"
                    onClicked: { if (ed.batch.running) ed.stopBatch(); else { ed.clearBatch(); edv.setSheet("") } } }
                Btn { objectName: "sheetGo"; primary: true; visible: !(edv.sheet === "batch" && (ed.batch.running || (ed.batch.results || []).length))
                    text: edv.sheet === "export" ? "Save" : edv.sheet === "batch" ? "Start" : ed.region ? "Keep" : "Save"
                    enabled: host && !host.editorCloseWorking && (edv.sheet !== "batch" || edv.batchFiles.length > 0); opacity: enabled ? 1 : 0.45
                    onClicked: {
                        if (edv.sheet === "export") { ed.saveCopy(edv.expKind, expName.text, edv.expWhat, edv.expBits, edv.expRate, edv.expCh); edv.setSheet("") }
                        else if (edv.sheet === "batch") ed.runBatch(edv.batchFiles, edv.batchRecipe, edv.batchKind)
                        else host.confirmEditorClose(true) } } } } }

    Toast { id: edToast; z: 50; anchors { horizontalCenter: parent.horizontalCenter; bottom: bench.top; bottomMargin: 14 } }
}
