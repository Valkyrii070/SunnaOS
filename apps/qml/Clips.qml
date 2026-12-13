import QtQuick

// Clips, "the cutting room": the library of footage on the left, the picture in the middle, the inspector on the
// right, and the timeline across the bottom: video tracks stacked above the main one (V1), sound tracks below it.
// What the viewer shows is drawn by the same engine that makes the finished video. The panels are Clips' own glass
// (as in Code), the timeline's tools float as islands over it, and the timeline itself sits on a deeper pane, as
// dense as ever. The picture stays on black, so colour is judged against nothing.
GlassWindow {
    id: win
    title: "Clips"; heading: Backend.name; width: 1400; height: 880; minimumWidth: 1100; minimumHeight: 700; glow: "bottom"; islandColor: glass; islandLineColor: glassLine
    property string tool: "select"                 // select | blade | slip
    property bool ripple: false
    property string tab: "video"
    property var sheet: null
    property string bin: ""
    property var dragMedia: null
    property bool mixer: false                     // the library island shows the mixer instead
    property bool boxing: false                    // drawing a box round something to follow
    property bool picking: false                   // clicking the screen's colour in the picture, to key it out
    property int segment: 0                        // the stretch of a speed ramp being set
    readonly property bool multicam: hasClip && clip.kind === "multicam"
    property real topH: Math.max(300, (height - 64) * 0.52)
    readonly property var clip: Backend.clip
    readonly property bool hasClip: !!clip.id
    onTabChanged: inspScroll.contentY = 0
    onClipChanged: { if (clip.segmentHere !== undefined && (clip.segments || []).every(function (s) { return s.k !== win.segment })) win.segment = clip.segmentHere }
    // (the stretch under the playhead follows it as it moves inside the same clip: it stayed on the first one found)
    Connections { target: Backend; function onFrameChanged() {
        if (win.tab !== "speed" || !(win.clip.segments || []).length) return
        var u = Backend.head - win.clip.at, k = win.segment
        win.clip.segments.forEach(function (s) { if (s.from - 1e-6 <= u) k = s.k })
        if (k !== win.segment) win.segment = k } }
    function speedLabel(v) { return v === 0 ? "held" : v < 1 ? Math.round(v * 100) + "%" : (Math.round(v * 100) / 100) + "×" }
    readonly property real z: Backend.zoom
    readonly property int headW: 132
    readonly property color cutBg: clearGlass ? deepGlass : Theme.t.dark ? "#101216" : "#F4F5F8"
    readonly property color laneA: clearGlass ? (Theme.t.dark ? Qt.rgba(1, 1, 1, 0.03) : Qt.rgba(0, 0, 0, 0.035)) : Theme.t.dark ? "#13161B" : "#F0F1F4"
    readonly property color laneB: clearGlass ? (Theme.t.dark ? Qt.rgba(1, 1, 1, 0.045) : Qt.rgba(0, 0, 0, 0.05)) : Theme.t.dark ? "#15181E" : "#ECEEF2"
    readonly property int toolsY: 64 + topH + 12      // the timeline's tools, as islands; the timeline under them
    function rowH(t) { return t.role === "captions" ? 40 : t.kind === "video" ? 66 : 52 }
    function ask(kind, extra) { keepTyping(); var s = extra || {}; s.kind = kind; sheet = s }
    // words typed a moment ago (a title, the film's name) and the Steady knob just let go are kept a beat later; a card
    // opening or the project changing keeps them now, so they land in the project they were typed in
    function keepTyping() { [titleSave, nameSave, steadyCommit].forEach(function (t) { if (t.running) { t.stop(); t.triggered() } }) }
    // projects, each in its own folder in Videos/Clips/Projects. The card's buttons call these (as the window test
    // does); a refusal is said by Backend in the toast, and the card stays as it was
    function showProjects() { if (!Backend.exporting) ask("projects", { list: Backend.projects() }); else toast.say("Wait for the video to finish, or stop it.", true) }
    function relist() { if (sheet && sheet.kind === "projects") sheet = { kind: "projects", list: Backend.projects() } }
    function newProject() { if (!Backend.exporting) ask("newProject", { from: "", list: Backend.projects() }); else toast.say("Wait for the video to finish, or stop it.", true) }
    function makeProject(name, from) { keepTyping(); if (!Backend.newProject(name, from || "")) sheet = null }
    function openProject(path) { keepTyping(); if (!Backend.openProject(path)) sheet = null }
    function duplicateProject(path) { if (Backend.duplicateProject(path)) relist() }
    function renameProject(path, name) { if (Backend.renameProject(path, name)) return false; relist(); return true }
    function deleteProject(path) { var why = Backend.deleteProject(path); if (!why) relist(); else sheet = Object.assign({}, sheet, { confirm: "" }) }
    function showBackups(path, name) { sheet = { kind: "projects", backupsOf: path, name: name, list: Backend.backups(path) } }
    function restoreBackup(path, file) { keepTyping(); if (!Backend.restoreBackup(path, file)) sheet = null }
    function renameOpen(text) { var why = Backend.renameOpen(text); if (why) filmName.text = Backend.name }
    property string libPick: ""          // the library item picked for Insert ( , ) and Overwrite ( . )
    property string blendFor: ""         // the track whose blend list is open
    property var marker: null            // the marker being named
    property point markerAt: Qt.point(0, 0)
    property point blendAt: Qt.point(0, 0)
    property string focusClip: ""        // the clip the keyboard is on (an edit draws the timeline again: it stays on it)
    function editIn(how) {
        if (!win.libPick) { toast.say("Click something in the library first, then " + (how === "insert" ? "Insert" : "Overwrite") + " puts it in at the playhead", true); return }
        var why = Backend.edit(win.libPick, how, ""); if (why) toast.say(why, true)
    }
    readonly property string trimNo: "It can't end there: it would be too short, run into the next clip, or the track is locked."
    // a title at the playhead, and its tab (only when it was made: a failure said why and went to the tab anyway)
    function newTitle() { if (Backend.addTitle("lower", -1)) win.tab = "title"; else toast.say("A title couldn't go in here", true) }
    function nextBlend(t) { var l = Backend.blends, k = 0; for (var i = 0; i < l.length; i++) if (l[i].key === (t.blend || "normal")) k = i; return l[(k + 1) % l.length] }
    function blendName(t) { var l = Backend.blends; for (var i = 0; i < l.length; i++) if (l[i].key === t.blend) return l[i].name; return "" }
    function tracksTop() { var y = 0, out = []; for (var i = 0; i < Backend.tracks.length; i++) { out.push(y); y += rowH(Backend.tracks[i]) + 4 } return out }
    function trackAt(y) { var tops = tracksTop(); for (var i = Backend.tracks.length - 1; i >= 0; i--) if (y >= tops[i]) return Backend.tracks[i]; return Backend.tracks.length ? Backend.tracks[0] : null }
    function clipColour(c) { return c.missing ? "#7F1D1D" : c.kind === "adjust" ? "#84CC16" : c.kind === "compound" ? "#EC4899" : c.kind === "multicam" ? "#22D3EE" : c.kind === "title" ? "#8B5CF6" : c.mediaKind === "audio" || c.audioTrack ? "#10B981" : c.mediaKind === "image" ? "#F59E0B" : "#3B82F6" }
    function tc(s) { var f = Backend.fps, n = Math.round(s * f), fr = n % f, sec = Math.floor(n / f) % 60, m = Math.floor(n / f / 60); return m + ":" + (sec < 10 ? "0" : "") + sec + ":" + (fr < 10 ? "0" : "") + fr }
    function dropMedia(px, py) {
        var d = dragMedia; dragMedia = null
        if (!d) return
        var p = lanes.mapFromItem(win.contentItem, px, py)
        if (p.x < 0 || p.y < 0 || p.x > lanes.width || p.y > lanes.height) return
        var t = trackAt(p.y + lanes.contentY), at = (p.x + lanes.contentX) / win.z
        var why = Backend.place(d.id, t ? t.id : "", at); if (why) toast.say(why, true); else win.libPick = ""
    }
    Connections { target: Backend; function onSaid(msg, wrong) { toast.say(msg, wrong) } }
    DropArea { anchors.fill: parent; enabled: !dragger.dragging; onDropped: function (d) { if (d.hasUrls) Backend.importFiles(d.urls) } }
    DragOut { id: dragger; shelf: Backend.dragShelf; onTrouble: function (why, bad) { toast.say(why, bad) } }

    // Judging colour: the Colour tab (grading, matching, the scopes) is open. The window drops its own colour and light
    // meanwhile (Theme.setJudging), and night light can step aside (Settings › Displays).
    readonly property bool judgingColour: win.hasClip && win.tab === "colour"
    onJudgingColourChanged: Theme.setJudging(judgingColour)
    Component.onDestruction: Theme.setJudging(false)
    // a sheet open, or a title or name being typed: the keys are theirs, not the timeline's (Escape still closes a sheet)
    readonly property bool keysFree: win.sheet === null && !win.typingText
    Shortcut { sequence: "Space"; enabled: win.keysFree; onActivated: Backend.toggle() }
    Shortcut { sequence: "K"; enabled: win.keysFree; onActivated: Backend.shuttle(0) }
    Shortcut { sequence: "L"; enabled: win.keysFree; onActivated: Backend.shuttle(1) }       // again: twice, four, eight times as fast
    Shortcut { sequence: "J"; enabled: win.keysFree; onActivated: Backend.shuttle(-1) }      // backwards, the same way
    Shortcut { sequence: ","; enabled: win.keysFree; onActivated: win.editIn("insert") }
    Shortcut { sequence: "."; enabled: win.keysFree; onActivated: win.editIn("overwrite") }
    // a picture or sound of the library, or of the picked clip, edited in the app that is made for it
    function editApp(media) { var m = Backend.media.find(function (x) { return x.id === media }); return !m || m.missing ? "" : m.kind === "image" ? "Easel" : m.kind === "audio" ? "Tempo" : "" }
    function editElsewhere(media) {
        if (editApp(media) !== "") Backend.editElsewhere(media); else toast.say("Pick a picture or a sound in the library or on the timeline first.", true) }
    Shortcut { sequence: "Ctrl+Shift+E"; enabled: win.keysFree; onActivated: win.editElsewhere(win.libPick || (win.hasClip && win.clip.media) || "") }
    Shortcut { sequence: "Ctrl+Shift+S"; enabled: win.keysFree; onActivated: Backend.saveFrame() }
    Shortcut { sequence: "Left"; enabled: win.keysFree; onActivated: Backend.step(-1) }
    Shortcut { sequence: "Right"; enabled: win.keysFree; onActivated: Backend.step(1) }
    Shortcut { sequence: "Shift+Left"; enabled: win.keysFree; onActivated: Backend.step(-Backend.fps) }
    Shortcut { sequence: "Shift+Right"; enabled: win.keysFree; onActivated: Backend.step(Backend.fps) }
    Shortcut { sequence: "Up"; enabled: win.keysFree; onActivated: Backend.jumpEdit(-1) }
    Shortcut { sequence: "Down"; enabled: win.keysFree; onActivated: Backend.jumpEdit(1) }
    Shortcut { sequence: "Home"; enabled: win.keysFree; onActivated: Backend.seek(0) }
    Shortcut { sequence: "End"; enabled: win.keysFree; onActivated: Backend.seek(Backend.length) }
    Shortcut { sequence: "B"; enabled: win.keysFree; onActivated: win.tool = win.tool === "blade" ? "select" : "blade" }
    Shortcut { sequence: "A"; enabled: win.keysFree; onActivated: win.tool = "select" }
    Shortcut { sequence: "Y"; enabled: win.keysFree; onActivated: win.tool = win.tool === "slip" ? "select" : "slip" }
    Shortcut { sequence: "I"; enabled: win.keysFree; onActivated: Backend.markRange("in") }
    Shortcut { sequence: "O"; enabled: win.keysFree; onActivated: Backend.markRange("out") }
    Shortcut { sequence: "Alt+X"; enabled: win.keysFree; onActivated: Backend.markRange("clear") }
    Shortcut { sequences: ["S", "Ctrl+B"]; enabled: win.keysFree; onActivated: { var n = Backend.cut(); if (!n) toast.say("Nothing under the playhead to cut", true) } }
    Shortcut { sequences: ["Delete", "Backspace"]; enabled: win.keysFree; onActivated: { if (Backend.picked.length) Backend.removePicked(win.ripple); else toast.say("Pick a clip first", true) } }
    Shortcut { sequence: "Shift+Delete"; enabled: win.keysFree; onActivated: Backend.removePicked(true) }
    Shortcut { sequence: "M"; enabled: win.keysFree; onActivated: Backend.addMarker("") }
    Shortcut { sequence: "Shift+Z"; enabled: win.keysFree; onActivated: Backend.setZoom(Math.max(4, Math.min(400, (lanes.width - 40) / Math.max(5, Backend.length)))) }
    Shortcut { sequence: "N"; enabled: win.keysFree; onActivated: { Backend.setSnapping(!Backend.snapping); toast.say(Backend.snapping ? "Snapping on" : "Snapping off", false) } }
    Shortcut { sequence: "T"; enabled: win.keysFree; onActivated: win.newTitle() }
    Shortcut { sequences: [StandardKey.Copy]; enabled: win.keysFree; onActivated: Backend.copyMedia(win.libPick) }     // the library's file: what dragging it out does
    Shortcut { sequence: "Ctrl+D"; enabled: win.keysFree; onActivated: Backend.duplicatePicked() }
    Shortcut { sequences: [StandardKey.Undo]; enabled: win.keysFree; onActivated: { if (Backend.canUndo) Backend.undo(); else toast.say("Nothing to undo", false) } }
    Shortcut { sequences: [StandardKey.Redo, "Ctrl+Shift+Z"]; enabled: win.keysFree; onActivated: { if (Backend.canRedo) Backend.redo(); else toast.say("Nothing to redo", false) } }
    Shortcut { sequences: ["=", "+"]; enabled: win.keysFree; onActivated: Backend.setZoom(win.z * 1.4) }
    Shortcut { sequence: "-"; enabled: win.keysFree; onActivated: Backend.setZoom(win.z / 1.4) }
    Shortcut { sequence: "Ctrl+E"; enabled: win.keysFree; onActivated: win.ask("export", { preset: "h264", quality: "high", size: "" }) }
    Shortcut { sequence: "Ctrl+O"; enabled: win.keysFree; onActivated: win.showProjects() }
    Shortcut { sequence: "Ctrl+N"; enabled: win.keysFree; onActivated: win.newProject() }
    Shortcut { sequence: "Escape"; onActivated: { if (win.marker) win.marker = null; else if (win.blendFor) win.blendFor = ""; else if (win.boxing) win.boxing = false; else if (win.picking) win.picking = false; else if (win.sheet) win.sheet = null
                                                   else if (win.libPick) win.libPick = ""
                                                   else if (win.mixer) win.mixer = false
                                                   else if (Backend.playing) Backend.pause()
                                                   else if (!win.hasClip && Backend.inside) Backend.closeCompound(); else Backend.pick("", false) } }
    Shortcut { sequence: "Alt+G"; enabled: win.keysFree; onActivated: { var why = Backend.makeCompound(); if (why) toast.say(why, true) } }
    Shortcut { sequence: "Return"; enabled: win.keysFree && win.hasClip && win.clip.kind === "compound"; onActivated: Backend.openCompound(win.clip.id) }
    // multicam: 1 to 4 cut to that angle at the playhead (while it plays, too)
    Repeater { model: 4
        Item { required property int index
            Shortcut { sequence: String(index + 1); enabled: win.keysFree && win.multicam; onActivated: Backend.cutTo(win.clip.id, index) } } }

    // ---------------------------------------------------------------- pieces
    component Knob: Item {
        id: knob
        property string label: ""
        property real value: 0
        property real from: 0
        property real to: 1
        property real zero: from
        property string unit: ""
        property int decimals: 2
        property string keyProp: ""
        property real keyboardStep: 0
        signal moved(real v)
        width: parent ? parent.width : 280; height: 40
        Label { y: 0; text: knob.label; font.pixelSize: 11; secondary: true }
        Label { anchors.right: keyBtn.visible ? keyBtn.left : parent.right; anchors.rightMargin: 6; y: 0; text: knob.value.toFixed(knob.decimals) + knob.unit; font.pixelSize: 11; font.family: Theme.t.fontMono
            MouseArea { anchors.fill: parent; onDoubleClicked: knob.moved(knob.zero) } }
        Pressable { id: keyBtn; visible: knob.keyProp !== "" && win.hasClip; anchors.right: parent.right; y: -2; width: 18; height: 18; radius: 4
            color: (win.clip.keys && win.clip.keys[knob.keyProp] && win.clip.keys[knob.keyProp].length) ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"
            onClicked: Backend.setKey(win.clip.id, knob.keyProp, knob.value)
            Text { anchors.centerIn: parent; text: "◆"; font.pixelSize: 10; color: parent.color === Theme.t.accent ? Theme.t.onAccent : Theme.t.text_secondary } }
        Meter { y: 22; width: parent.width; interactive: true; value: (knob.value - knob.from) / (knob.to - knob.from)
            name: knob.label; valueText: knob.value.toFixed(knob.decimals) + knob.unit
            function step(by) {
                var delta = knob.keyboardStep > 0 ? 100 * by * knob.keyboardStep / (knob.to - knob.from) : by
                moved(Math.max(0, Math.min(1, frac + delta)))
            }
            onMoved: function (v) { knob.moved(knob.from + v * (knob.to - knob.from)) } }
    }
    component Wheel: Item {
        id: wh
        property string label: ""
        property var at: [0, 0]
        signal moved(var xy)
        width: 92; height: 112
        // from the keyboard: the arrows push the colour that way, Home puts it back in the middle
        activeFocusOnTab: true
        Accessible.role: Accessible.Dial
        Accessible.name: label + " colour"
        Accessible.description: "Across " + Math.round((at[0] || 0) * 100) + ", up " + Math.round((at[1] || 0) * 100)
        Keys.onShortcutOverride: function (e) { e.accepted = [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Home].indexOf(e.key) >= 0 }
        Keys.onPressed: function (e) {
            var x = wh.at[0] || 0, y = wh.at[1] || 0, d = 0.05
            if (e.key === Qt.Key_Left) x -= d; else if (e.key === Qt.Key_Right) x += d; else if (e.key === Qt.Key_Up) y += d; else if (e.key === Qt.Key_Down) y -= d
            else if (e.key === Qt.Key_Home) { x = 0; y = 0 } else return
            var r = Math.sqrt(x * x + y * y); if (r > 1) { x /= r; y /= r }
            wh.moved([Math.round(x * 100) / 100, Math.round(y * 100) / 100]); e.accepted = true }
        Rectangle { visible: wh.activeFocus; x: 1; y: -3; width: 90; height: 90; radius: 45; color: "transparent"; border.width: 2; border.color: Theme.t.accent; z: 5 }
        Rectangle { id: disc; width: 84; height: 84; radius: 42; x: 4
            gradient: Gradient { orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#33FF3B30" } GradientStop { position: 0.5; color: "#3330D158" } GradientStop { position: 1; color: "#330A84FF" } }
            border.width: 1; border.color: Theme.t.islandLine
            Rectangle { anchors.centerIn: parent; width: 4; height: 4; radius: 2; color: Theme.t.text_secondary }
            Rectangle { width: 14; height: 14; radius: 7; color: "#FFFFFF"; border.width: 2; border.color: Theme.t.accent
                x: 35 + (wh.at[0] || 0) * 35; y: 35 - (wh.at[1] || 0) * 35 }
            MouseArea { anchors.fill: parent
                function put(m) { var dx = (m.x - 42) / 35, dy = -(m.y - 42) / 35, r = Math.sqrt(dx * dx + dy * dy); if (r > 1) { dx /= r; dy /= r } wh.moved([Math.round(dx * 100) / 100, Math.round(dy * 100) / 100]) }
                onPressed: function (m) { put(m) } onPositionChanged: function (m) { put(m) } onDoubleClicked: wh.moved([0, 0]) } }
        Label { anchors.horizontalCenter: disc.horizontalCenter; y: 90; text: wh.label; font.pixelSize: 11; secondary: true }
    }
    // a colour curve: drag points, click to add one, double-click a point to take it away
    component CurvePad: Item {
        id: pad
        property var points: [[0, 0], [1, 1]]
        property color ink: Theme.t.text
        property var dragPts: null
        property int dragging: -1
        readonly property var shown: dragPts || points
        signal changed(var points)
        width: parent ? parent.width : 280; height: width * 0.72
        Rectangle { anchors.fill: parent; radius: 12; color: Theme.t.dark ? "#0E1014" : "#F1F2F5"; border.width: 1; border.color: Theme.t.islandLine }
        Canvas { id: cv; anchors.fill: parent; anchors.margins: 10
            property var samples: Backend.curveSamples(pad.shown)
            onSamplesChanged: requestPaint()
            Connections { target: pad; function onShownChanged() { cv.samples = Backend.curveSamples(pad.shown) } }
            onPaint: { var c = getContext("2d"), w = width, h = height; c.reset()
                c.strokeStyle = Theme.t.dark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.08)"; c.lineWidth = 1
                for (var k = 1; k < 4; k++) { c.beginPath(); c.moveTo(w * k / 4, 0); c.lineTo(w * k / 4, h); c.moveTo(0, h * k / 4); c.lineTo(w, h * k / 4); c.stroke() }
                c.beginPath(); c.moveTo(0, h); c.lineTo(w, 0); c.stroke()
                c.strokeStyle = pad.ink; c.lineWidth = 2; c.beginPath()
                for (var i = 0; i < samples.length; i++) { var x = w * i / (samples.length - 1), y = h * (1 - samples[i]); if (i) c.lineTo(x, y); else c.moveTo(x, y) }
                c.stroke(); c.fillStyle = Theme.t.dark ? "#0E1014" : "#FFFFFF"
                for (var j = 0; j < pad.shown.length; j++) { c.beginPath(); c.arc(w * pad.shown[j][0], h * (1 - pad.shown[j][1]), 5, 0, Math.PI * 2); c.fill(); c.stroke() } } }
        MouseArea { anchors.fill: cv; preventStealing: true
            function at(m) { return [Math.max(0, Math.min(1, m.x / width)), Math.max(0, Math.min(1, 1 - m.y / height))] }
            onPressed: function (m) { var p = at(m), list = pad.points.map(function (q) { return [q[0], q[1]] }), best = -1, bd = 0.06
                for (var i = 0; i < list.length; i++) { var d = Math.abs(list[i][0] - p[0]) + Math.abs(list[i][1] - p[1]); if (d < bd) { bd = d; best = i } }
                if (best < 0) { list.push(p); list.sort(function (a, b) { return a[0] - b[0] }); best = list.indexOf(p) }
                pad.dragPts = list; pad.dragging = best }
            onPositionChanged: function (m) { if (pad.dragging < 0) return; var p = at(m), list = pad.dragPts.slice(), i = pad.dragging
                var lo = i > 0 ? list[i - 1][0] + 0.01 : 0, hi = i < list.length - 1 ? list[i + 1][0] - 0.01 : 1
                list[i] = [i === 0 ? 0 : i === list.length - 1 ? 1 : Math.max(lo, Math.min(hi, p[0])), p[1]]; pad.dragPts = list }
            onReleased: { if (pad.dragPts) pad.changed(pad.dragPts); pad.dragPts = null; pad.dragging = -1 }
            onDoubleClicked: function (m) { var p = at(m), list = pad.points.slice()
                for (var i = 1; i < list.length - 1; i++) if (Math.abs(list[i][0] - p[0]) + Math.abs(list[i][1] - p[1]) < 0.06) { list.splice(i, 1); pad.changed(list); return } } }
    }
    // one channel of the mixer: meter, fader, pan, mute and solo
    component Strip: Item {
        id: strip
        property var track: ({})
        readonly property real gain: track.gain || 0
        readonly property real pan: track.pan || 0
        readonly property real level: Backend.levels[track.id] || 0
        readonly property bool quiet: !!track.muted || (Backend.anySolo && !track.solo)
        width: 66; height: parent ? parent.height : 300
        function dbToPos(db) { return Math.pow((db + 60) / 72, 1.6) }          // more room near 0 dB, where it matters
        function posToDb(p) { return Math.round((Math.pow(Math.max(0, Math.min(1, p)), 1 / 1.6) * 72 - 60) * 2) / 2 }
        Rectangle { anchors.fill: parent; radius: 12; color: Theme.t.dark ? "#121419" : "#F3F4F7"; border.width: 1; border.color: Theme.t.islandLine }
        Label { x: 6; y: 8; width: parent.width - 12; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; text: strip.track.name || ""; font.pixelSize: 11; font.weight: Font.DemiBold }
        Label { x: 6; y: 24; width: parent.width - 12; horizontalAlignment: Text.AlignHCenter; text: (strip.gain > 0 ? "+" : "") + strip.gain.toFixed(1); font.family: Theme.t.fontMono; font.pixelSize: 10; secondary: true }
        // pan
        Item { id: panBox; x: 8; y: 42; width: parent.width - 16; height: 14
            activeFocusOnTab: true                           // Left/Right pan it, Home to the middle
            Accessible.role: Accessible.Slider; Accessible.name: (strip.track.name || "") + " pan"
            Accessible.description: Math.abs(strip.pan) < 0.01 ? "centre" : (strip.pan < 0 ? "left " : "right ") + Math.round(Math.abs(strip.pan) * 100)
            Keys.onShortcutOverride: function (e) { e.accepted = [Qt.Key_Left, Qt.Key_Right, Qt.Key_Home].indexOf(e.key) >= 0 }
            Keys.onPressed: function (e) { var v = e.key === Qt.Key_Left ? strip.pan - 0.1 : e.key === Qt.Key_Right ? strip.pan + 0.1 : e.key === Qt.Key_Home ? 0 : NaN
                if (isNaN(v)) return; Backend.setTrack(strip.track.id, "pan", Math.abs(v) < 0.06 ? 0 : Math.max(-1, Math.min(1, v))); e.accepted = true }
            Rectangle { visible: panBox.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: 6; color: "transparent"; border.width: 2; border.color: Theme.t.accent }
            Rectangle { y: 6; width: parent.width; height: 2; radius: 1; color: Theme.t.islandLine }
            Rectangle { x: parent.width / 2 - 1; y: 2; width: 2; height: 10; color: Theme.t.text_secondary; opacity: 0.5 }
            Rectangle { x: (strip.pan + 1) / 2 * (parent.width - 10); y: 2; width: 10; height: 10; radius: 5; color: "#43D9B8" }
            MouseArea { anchors.fill: parent; anchors.margins: -4; preventStealing: true
                function put(m) { var v = Math.max(-1, Math.min(1, (m.x - 5) / (width - 18) * 2 - 1)); Backend.setTrack(strip.track.id, "pan", Math.abs(v) < 0.06 ? 0 : v) }
                onPressed: function (m) { put(m) } onPositionChanged: function (m) { put(m) } onDoubleClicked: Backend.setTrack(strip.track.id, "pan", 0) } }
        Label { x: 4; y: 56; width: parent.width - 8; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 9; secondary: true
            text: Math.abs(strip.pan) < 0.01 ? "centre" : (strip.pan < 0 ? "L " : "R ") + Math.round(Math.abs(strip.pan) * 100) }
        // fader and meter
        Item { id: fader; x: 8; y: 74; width: parent.width - 16; height: parent.height - 74 - 40
            activeFocusOnTab: true                           // Up/Down half a dB, Page Up/Down 6 dB, Home to 0 dB
            Accessible.role: Accessible.Slider; Accessible.name: (strip.track.name || "") + " volume"
            Accessible.description: (strip.gain > 0 ? "+" : "") + strip.gain.toFixed(1) + " dB"
            Keys.onShortcutOverride: function (e) { e.accepted = [Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home].indexOf(e.key) >= 0 }
            Keys.onPressed: function (e) {
                var g = e.key === Qt.Key_Up ? strip.gain + 0.5 : e.key === Qt.Key_Down ? strip.gain - 0.5 : e.key === Qt.Key_PageUp ? strip.gain + 6 : e.key === Qt.Key_PageDown ? strip.gain - 6 : e.key === Qt.Key_Home ? 0 : NaN
                if (isNaN(g)) return; Backend.setTrack(strip.track.id, "gain", Math.max(-60, Math.min(12, g))); e.accepted = true }
            Rectangle { visible: fader.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: 6; color: "transparent"; border.width: 2; border.color: Theme.t.accent }
            Rectangle { id: meter; x: 2; width: 6; height: parent.height; radius: 3; color: Theme.t.dark ? "#1F232B" : "#E1E4EA"
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; radius: 3; height: parent.height * (strip.quiet ? 0 : strip.level)
                    gradient: Gradient { GradientStop { position: 0; color: "#FF5A4F" } GradientStop { position: 0.12; color: "#F5C542" } GradientStop { position: 0.3; color: "#3DDC6E" } GradientStop { position: 1; color: "#2BAA5A" } }
                    Behavior on height { NumberAnimation { duration: 90 } } } }
            Rectangle { x: parent.width / 2; width: 4; height: parent.height; radius: 2; color: Theme.t.islandLine }
            Rectangle { x: parent.width / 2 - 6; y: parent.height * (1 - strip.dbToPos(0)); width: 16; height: 1; color: Theme.t.text_secondary; opacity: 0.6 }
            Rectangle { id: knobF; x: parent.width / 2 - 13; width: 30; height: 14; radius: 5; y: (parent.height - height) * (1 - strip.dbToPos(strip.gain))
                color: Theme.t.dark ? "#E7E9EE" : "#FFFFFF"; border.width: 1; border.color: Theme.t.islandLine
                Rectangle { anchors.centerIn: parent; width: 18; height: 2; color: "#43D9B8" } }
            MouseArea { anchors.fill: parent; preventStealing: true; cursorShape: Qt.SizeVerCursor
                function put(m) { Backend.setTrack(strip.track.id, "gain", strip.posToDb(1 - (m.y - 7) / (height - 14))) }
                onPressed: function (m) { put(m) } onPositionChanged: function (m) { put(m) } onDoubleClicked: Backend.setTrack(strip.track.id, "gain", 0) } }
        Row { anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 8 } spacing: 4
            Pressable { width: 24; height: 24; radius: 6; color: strip.track.muted ? Theme.t.danger : hovered ? Theme.t.hover : "transparent"
                onClicked: Backend.setTrack(strip.track.id, "muted", !strip.track.muted)
                Text { anchors.centerIn: parent; text: "M"; font.pixelSize: 11; font.weight: Font.Bold; color: strip.track.muted ? "#FFFFFF" : Theme.t.text } }
            Pressable { width: 24; height: 24; radius: 6; color: strip.track.solo ? "#F5C542" : hovered ? Theme.t.hover : "transparent"
                onClicked: Backend.setTrack(strip.track.id, "solo", !strip.track.solo)
                Text { anchors.centerIn: parent; text: "S"; font.pixelSize: 11; font.weight: Font.Bold; color: strip.track.solo ? "#111111" : Theme.t.text } } }
    }
    component Chips: Flow {
        id: chips
        property var items: []        // [[id, name]]
        property string current: ""
        signal chosen(string id)
        width: parent ? parent.width : 280; spacing: 6
        Repeater { model: chips.items
            Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: chips.current === String(modelData[0]); onClicked: chips.chosen(String(modelData[0])) } }
    }
    component FocusFlick: Flickable {
        id: view
        Connections {
            target: win
            enabled: view.visible
            function onActiveFocusItemChanged() {
                var item = win.activeFocusItem
                for (var node = item; node; node = node.parent) {
                    if (node !== view.contentItem) continue
                    var top = item.mapToItem(view.contentItem, 0, 0).y - 4
                    var bottom = top + item.height + 8
                    var y = Math.max(bottom - view.height, Math.min(view.contentY, top))
                    view.contentY = Math.max(0, Math.min(y, view.contentHeight - view.height))
                    break
                }
            }
        }
    }
    // one of a title's colours (its letters, band or outline): typed as #RRGGBB, or chosen in the panel its dot opens
    property string colouring: ""                  // the one whose panel is open (style.colour…)
    component Swatches: Column {
        id: sw
        property string key: "colour"                 // style.colour, style.boxColour, style.outlineColour
        property string what: "Letters"
        property string fallback: "#FFFFFF"
        readonly property string current: win.clip && win.clip.style ? (win.clip.style[key] || fallback) : fallback
        onCurrentChanged: hexF.text = current
        width: parent ? parent.width : 280; spacing: 8
        Row { width: parent.width; spacing: 8
            Label { width: 54; anchors.verticalCenter: parent.verticalCenter; text: sw.what; font.pixelSize: 12 }
            Pressable { objectName: sw.key + "Dot"; width: 26; height: 26; radius: 13; anchors.verticalCenter: parent.verticalCenter
                name: sw.what + " colour: choose another"; Accessible.checkable: true; Accessible.checked: win.colouring === sw.key
                onClicked: win.colouring = win.colouring === sw.key ? "" : sw.key
                ChipColour { sample: sw.current } }
            TextBox { id: hexF; objectName: sw.key + "Hex"; width: Math.min(126, parent.width - 96); height: 30
                name: sw.what + " colour in hexadecimal"; placeholder: "#RRGGBB"; mono: true; text: sw.current
                onAccepted: {
                    Backend.set(win.clip.id, "style." + sw.key, text)
                    text = sw.current
                } } }
        ColourPanel { objectName: sw.key + "Panel"; visible: win.colouring === sw.key; width: parent.width; fieldHeight: 120; colours: Backend.colours
            current: sw.current; subject: (win.clip ? win.clip.id : "") + " " + sw.key; own: Backend.titleColours
            onChosen: function (c) { if (win.clip && win.clip.id) Backend.set(win.clip.id, "style." + sw.key, c) } } }
    component ChipColour: Rectangle {
        property color sample
        width: 26; height: 26; radius: width / 2; color: Theme.t.text
        Rectangle { anchors { fill: parent; margins: 1 } radius: width / 2; color: Theme.t.group
            Rectangle { anchors { fill: parent; margins: 1 } radius: width / 2; color: parent.parent.sample } }
    }

    islands: [
        Island { objectName: "mainIsland"; anchors { right: parent.right; rightMargin: win.liftRight } y: win.topY; color: win.topGlass; border.color: win.topGlassLine
            Seg { icon: "back"; tip: "Undo (Ctrl+Z)"; enabled: Backend.canUndo; opacity: Backend.canUndo ? 1 : 0.4; onClicked: Backend.undo() }
            Seg { icon: "forward"; tip: "Redo"; enabled: Backend.canRedo; opacity: Backend.canRedo ? 1 : 0.4; onClicked: Backend.redo() }
            IslandGap {}
            Seg { icon: "plus"; text: "Import"; onClicked: win.ask("import", { list: Backend.mediaChoices() }) }
            Seg { icon: "edit"; text: "Title"; onClicked: win.newTitle() }
            Seg { objectName: "adjustBtn"; icon: "contrast"; text: "Adjustment"; tip: "A layer whose colour and effects change everything under it"
                onClicked: { Backend.addAdjustment(-1); win.tab = "colour" } }
            Seg { objectName: "multicamBtn"; visible: Backend.picked.length >= 2 && Backend.picked.length <= 4; icon: "split"; text: "Multicam"
                tip: "The picked clips are the same moment from different cameras: line them up by their sound"; onClicked: { win.tab = "angles"; Backend.makeMulticam() } }
            Seg { objectName: "compoundBtn"; visible: Backend.picked.length >= 2 || (Backend.picked.length === 1 && win.clip.kind !== "compound"); text: "Compound"
                tip: "Alt+G: put the picked clips together as one clip, to move, trim and grade as one, and open to edit inside"
                onClicked: { var why = Backend.makeCompound(); if (why) toast.say(why, true) } }
            IslandGap {}
            Seg { icon: "download"; text: Backend.exporting ? Math.round(Backend.exportShare * 100) + "%" : "Export"; on: Backend.exporting
                onClicked: win.ask("export", { preset: "h264", quality: "high", size: "" }) } },
        Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 24 } },
        // a marker: its name (the chapter's, exported), its colour, or gone
        MouseArea { visible: !!win.marker; anchors.fill: parent; z: 60; onClicked: { Backend.setMarker(win.marker.t, markName.text, ""); win.marker = null } },
        Rectangle { objectName: "markerCard"; visible: !!win.marker; z: 61; x: Math.min(win.markerAt.x, win.width - width - 10); y: win.markerAt.y + 6
            width: 260; height: 124; radius: 12; color: Theme.t.dark ? "#F01C1C22" : "#F8FFFFFF"; border.width: 1; border.color: win.glassLine
            TextBox { id: markName; objectName: "markerName"; x: 10; y: 10; width: parent.width - 20; height: 34; name: "Marker name"; placeholder: "Its name (the chapter's)"
                onAccepted: { Backend.setMarker(win.marker.t, text, ""); win.marker = null } }
            Row { x: 10; y: 52; spacing: 6
                Repeater { model: Backend.markerColours
                    Pressable { required property var modelData; width: 26; height: 26; radius: 13; color: modelData; border.width: win.marker && win.marker.colour === modelData ? 3 : 1
                        border.color: win.marker && win.marker.colour === modelData ? Theme.t.accent : win.glassLine; Accessible.name: "Colour " + modelData
                        onClicked: { Backend.setMarker(win.marker.t, markName.text, modelData); win.marker = null } } } }
            Btn { x: 10; y: 86; text: "Delete Marker"; onClicked: { Backend.removeMarker(win.marker.t); win.marker = null } }
            Btn { anchors { right: parent.right; rightMargin: 10 } y: 86; primary: true; text: "Done"; onClicked: { Backend.setMarker(win.marker.t, markName.text, ""); win.marker = null } } },
        // a layer's blends, all of them, the one in use ticked (it was a 9 px word clicked through ten in turn)
        MouseArea { visible: win.blendFor !== ""; anchors.fill: parent; z: 60; onClicked: win.blendFor = "" },
        Rectangle { objectName: "blendList"; visible: win.blendFor !== ""; z: 61; x: win.blendAt.x; y: Math.min(win.blendAt.y + 4, win.height - height - 10)
            width: 190; height: blendCol.height + 12; radius: 12; color: Theme.t.dark ? "#F01C1C22" : "#F8FFFFFF"; border.width: 1; border.color: win.glassLine
            readonly property var track: (Backend.tracks || []).find(function (x) { return x.id === win.blendFor }) || ({})
            Column { id: blendCol; x: 6; y: 6; width: parent.width - 12
                Repeater { model: Backend.blends
                    Pressable { required property var modelData; width: blendCol.width; height: 28; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                        readonly property bool here: (parent.parent.track.blend || "normal") === modelData.key
                        Accessible.name: modelData.name + (here ? ", in use" : "")
                        onClicked: { Backend.setTrack(win.blendFor, "blend", modelData.key); win.blendFor = "" }
                        Glyph { visible: parent.here; name: "check"; size: 14; ink: Theme.t.accent; x: 8; anchors.verticalCenter: parent.verticalCenter }
                        Label { x: 28; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12 } } } } },
        // a library item being dragged to the timeline
        Rectangle { visible: !!win.dragMedia; z: 40; x: win.dragMedia ? win.dragMedia.x - 60 : 0; y: win.dragMedia ? win.dragMedia.y - 18 : 0; width: 120; height: 36; radius: 10; opacity: 0.85
            color: Theme.t.accent; Label { anchors.centerIn: parent; width: 108; elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter; text: win.dragMedia ? win.dragMedia.name : ""; color: Theme.t.onAccent; font.pixelSize: 11 } },

        Item { anchors.fill: parent; z: 30; visible: win.sheet !== null
            // (a card closed with the keys still in its name box: the hidden box kept them, and every shortcut waited)
            onVisibleChanged: if (!visible && win.activeFocusItem && !win.activeFocusItem.visible) win.activeFocusItem.focus = false
            Rectangle { anchors.fill: parent; radius: win.r; color: Theme.t.scrim; MouseArea { anchors.fill: parent; onClicked: if (!Backend.exporting) win.sheet = null } }
            Rectangle { id: card; anchors.centerIn: parent; width: Math.min(560, parent.width - 48); radius: 18; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                readonly property string kind: win.sheet ? win.sheet.kind : ""
                height: kind === "export" ? (Backend.markedRange.length === 2 ? 566 : 520) + (Backend.chapters.length >= 2 ? 40 : 0) + (!!win.sheet && ["h265", "av1"].indexOf(win.sheet.preset) >= 0 ? 40 : 0) : kind === "captions" ? Math.min(win.height - 100, 330 + Math.min(6, capFiles.count) * 36)
                        : kind === "newProject" ? Math.min(win.height - 100, projectForm.y + projectForm.contentHeight + 70)
                        : kind === "projects" ? Math.min(win.height - 100, projList.y + 74 + Math.max(1, projRows.count + backRows.count) * 48 + trashSpace)
                        : Math.min(win.height - 100, 150 + Math.max(1, picks.count) * 40)
                property Item firstProjectControl
                function updateProjectFocus() {
                    if (kind === "projects")
                        firstProjectControl = projRows.itemAt(0) || backRows.itemAt(0) || (win.sheet.backupsOf ? backBtn : addProject)
                }
                readonly property real trashSpace: trashPrompt.visible ? trashPrompt.implicitHeight + 16 : 0
                MouseArea { anchors.fill: parent }
                Label { x: 24; y: 20; width: parent.width - 48; elide: Text.ElideRight; font.pixelSize: 17; font.weight: Font.DemiBold
                    text: card.kind === "export" ? "Make the video" : card.kind === "captions" ? "Captions" : card.kind === "newProject" ? "New project"
                        : card.kind === "projects" ? (win.sheet.backupsOf ? "Backups of " + win.sheet.name : "Your projects") : "Bring in footage, music and pictures" }
                // ---- your projects: newest first; a click opens one (the one open now is already saved)
                Label { id: projectsAbout; visible: card.kind === "projects"; x: 24; y: 46; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: win.sheet && win.sheet.backupsOf ? "Saved as you edit, every ten minutes at most. Choosing one opens it as a new project; nothing is written over."
                        : "Kept in Videos › Clips › Projects. Your footage stays where it is." }
                FocusFlick { id: projList; objectName: "projList"; visible: card.kind === "projects"; x: 20
                    y: projectsAbout.y + projectsAbout.height + 10; width: card.width - 40; height: Math.max(0, card.height - y - 66 - card.trashSpace); clip: true
                    contentHeight: (projRows.count + backRows.count) * 48 + 8; boundsBehavior: Flickable.StopAtBounds
                    Repeater { id: projRows; onCountChanged: Qt.callLater(card.updateProjectFocus); model: card.kind === "projects" && !win.sheet.backupsOf ? win.sheet.list : []
                        Pressable { id: prow; required property var modelData; required property int index; x: 4; y: 4 + index * 48; width: projList.width - 20; height: 46; radius: 9
                            readonly property bool naming: !!win.sheet && win.sheet.renaming === modelData.path
                            name: modelData.name + (modelData.open ? ", open now" : "") + ", edited " + modelData.when + ", " + Backend.clockOf(modelData.length)
                            color: modelData.open ? Qt.alpha(Theme.t.accent, 0.14) : hovered ? Theme.t.hover : "transparent"
                            activeFocusOnTab: !naming
                            onClicked: if (!naming) win.openProject(modelData.path)
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "video"; size: 15 }
                            Label { visible: !prow.naming; x: 36; y: 6; width: parent.width - 200; elide: Text.ElideRight; text: prow.modelData.name; font.weight: Font.DemiBold }
                            Label { visible: !prow.naming; x: 36; y: 25; width: parent.width - 200; elide: Text.ElideRight; font.pixelSize: 11; secondary: true
                                text: (prow.modelData.open ? "open now · " : "") + "edited " + prow.modelData.when + " · " + Backend.clockOf(prow.modelData.length) }
                            TextBox { id: newName; visible: prow.naming; x: 36; y: 5; width: parent.width - 200; height: 36; name: "New name for " + prow.modelData.name; placeholder: prow.modelData.name
                                onVisibleChanged: if (visible) { text = prow.modelData.name; focusIn() }
                                onAccepted: win.renameProject(prow.modelData.path, text) }
                            Row { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } spacing: 2
                                Seg { visible: prow.naming; text: "Rename"; onClicked: win.renameProject(prow.modelData.path, newName.text) }
                                Seg { visible: prow.naming; icon: "x"; tip: "Don't rename"; onClicked: win.relist() }
                                Seg { objectName: "projDup"; name: "Duplicate " + prow.modelData.name; visible: !prow.naming; icon: "copy"; tip: "Duplicate"; onClicked: win.duplicateProject(prow.modelData.path) }
                                Seg { objectName: "projRename"; name: "Rename " + prow.modelData.name; visible: !prow.naming; icon: "edit"; tip: "Rename"; onClicked: win.sheet = Object.assign({}, win.sheet, { renaming: prow.modelData.path, confirm: "" }) }
                                Seg { objectName: "projBackups"; name: "Show backups of " + prow.modelData.name; visible: !prow.naming; icon: "history"; tip: "Backups…"; onClicked: win.showBackups(prow.modelData.path, prow.modelData.name) }
                                Seg { objectName: "projDelete"; name: "Delete " + prow.modelData.name; visible: !prow.naming; icon: "trash"; danger: true; tip: "Delete"
                                    onClicked: win.sheet = Object.assign({}, win.sheet, { confirm: prow.modelData.path, confirmName: prow.modelData.name, renaming: "" }) } } } }
                    Repeater { id: backRows; onCountChanged: Qt.callLater(card.updateProjectFocus); model: card.kind === "projects" && win.sheet.backupsOf ? win.sheet.list : []
                        Pressable { required property var modelData; required property int index; x: 4; y: 4 + index * 48; width: projList.width - 20; height: 46; radius: 9
                            name: "Open the backup from " + modelData.when + " as a new project"; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: win.restoreBackup(win.sheet.backupsOf, modelData.file)
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "history"; size: 15 }
                            Label { x: 36; anchors.verticalCenter: parent.verticalCenter; text: modelData.when }
                            Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: "Open as a new project"; secondary: true; font.pixelSize: 11 } } } }
                ScrollRail { flick: projList; visible: projList.visible && needed }
                Label { visible: card.kind === "projects" && projRows.count + backRows.count === 0; x: 24; y: projList.y + 8
                    width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: win.sheet && win.sheet.backupsOf ? "No backups yet: the first is made when the project opens." : "No projects yet: the one you edit is saved as you go." }
                Label { id: trashPrompt; visible: card.kind === "projects" && !!(win.sheet && win.sheet.confirm); x: 24; anchors { bottom: parent.bottom; bottomMargin: 70 } width: parent.width - 48; wrapMode: Text.WordWrap; font.pixelSize: 13
                    text: win.sheet && win.sheet.confirm ? "Move “" + win.sheet.confirmName + "” to the Trash? Your footage files aren't touched." : "" }
                // ---- a new project: empty, or a copy of another (an intro made once)
                FocusFlick { id: projectForm; visible: card.kind === "newProject"; x: 20; y: 56; width: parent.width - 40
                    property var sources: []
                    height: Math.max(0, card.height - y - 70); contentHeight: projectFields.height + 8
                    clip: true; boundsBehavior: Flickable.StopAtBounds
                    Column { id: projectFields; x: 4; y: 4; width: projectForm.width - 20; spacing: 8
                        Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; text: "The project you're in stays saved: Projects (Ctrl+O) opens it again." }
                        TextBox { id: projName; width: parent.width; placeholder: "My Movie"; name: "The new project's name"; onAccepted: win.makeProject(text, win.sheet.from) }
                        Label { text: "START FROM"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                        Repeater { model: projectForm.sources
                            Pressable { id: source; required property var modelData; width: projectFields.width; height: 30
                                readonly property bool chosen: !!win.sheet && win.sheet.from === modelData.path
                                name: modelData.path ? "A copy of " + modelData.name : "Empty"
                                color: chosen ? Theme.t.accent : hovered ? Theme.t.hover : Theme.t.group
                                Accessible.checkable: true; Accessible.checked: chosen
                                onClicked: win.sheet = Object.assign({}, win.sheet, { from: modelData.path })
                                Label { x: 12; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 24; elide: Text.ElideRight
                                    text: source.name; color: source.chosen ? Theme.t.onAccent : Theme.t.text } } } } }
                ScrollRail { flick: projectForm; visible: projectForm.visible && needed }
                onKindChanged: {
                    if (kind === "newProject") {
                        projectForm.sources = [{ name: "", path: "" }].concat(win.sheet.list.slice(0, 6))
                        projectForm.contentY = 0
                        projName.text = ""
                        projName.focusIn()
                    }
                    else if (kind === "projects") {
                        projList.contentY = 0
                        Qt.callLater(function () {
                            card.updateProjectFocus()
                            if (card.kind === "projects" && card.firstProjectControl) card.firstProjectControl.forceActiveFocus()
                        })
                    }
                }
                Label { visible: card.kind === "import"; x: 24; y: 46; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: picks.count ? "From Videos, Music, Pictures and Downloads. You can also drop files or folders on the window." : "No videos, music or pictures in Videos, Music, Pictures or Downloads. Drop files on the window instead." }
                Flickable { id: pickList; visible: card.kind === "import"; x: 16; y: 76; width: card.width - 32; height: card.height - 76 - 66; clip: true
                    contentHeight: picks.count * 40; boundsBehavior: Flickable.StopAtBounds      // (a long list scrolls in the card)
                Repeater { id: picks; model: card.kind === "import" ? win.sheet.list : []
                    Pressable { required property var modelData; required property int index; x: 0; y: index * 40; width: pickList.width; height: 38; radius: 9
                        color: hovered ? Theme.t.hover : "transparent"; opacity: modelData.known ? 0.5 : 1
                        onClicked: { if (!modelData.known) { Backend.importFiles([modelData.path]); var l = win.sheet.list.slice(); l[index] = Object.assign({}, modelData, { known: true }); win.sheet = { kind: "import", list: l } } }
                        Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: modelData.kind === "audio" ? "music" : modelData.kind === "image" ? "image" : "video"; size: 15 }
                        Label { x: 36; width: parent.width - 170; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; text: modelData.name }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.known ? "in the library" : modelData.where; secondary: true; font.pixelSize: 11 } } } }
                Column { visible: card.kind === "captions"; x: 24; y: 50; width: parent.width - 48; spacing: 10
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                        text: Backend.captions.length ? Backend.captions.length + " caption" + (Backend.captions.length === 1 ? "" : "s") + " on the Captions track. They're burned into the video and saved alongside it as an .srt file."
                                                      : "Captions go on their own track at the top, as words in a box at the bottom of the picture." }
                    Flow { width: parent.width; spacing: 8
                        Btn { text: "Add One Here"; onClicked: { var why = Backend.addCaption(); if (why) toast.say(why, true); else { win.sheet = null; win.tab = "title" } } }
                        Btn { objectName: "transcribeBtn"; primary: true; enabled: !!(win.sheet && win.sheet.tool) && !Backend.words.busy; opacity: enabled ? 1 : 0.5
                            text: Backend.words.busy ? "Listening…" : "Write Them from Speech"; onClicked: Backend.transcribe("") }
                        Btn { visible: Backend.words.busy; danger: true; text: "Stop"; onClicked: Backend.stopTranscribing() } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: Backend.words.busy ? Backend.words.step : win.sheet && win.sheet.tool ? "Uses " + win.sheet.tool + ", on this computer: nothing is sent anywhere. Check the words afterwards; names get misheard."
                            : "Writing captions from speech needs whisper.cpp with a speech model, or the faster-whisper package. Nothing is sent anywhere." }
                    Row { spacing: 8; visible: Backend.captions.length > 0
                        Label { text: "Save as"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                        Seg { text: ".srt"; onClicked: Backend.exportCaptions("srt") }
                        Seg { text: ".vtt (for the web)"; onClicked: Backend.exportCaptions("vtt") } }
                    Label { text: "BRING IN CAPTIONS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 4 }
                    Label { visible: capFiles.count === 0; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true; text: "No .srt or .vtt files in Videos, Downloads, Documents or the Desktop." }
                    Column { width: parent.width; spacing: 0
                        Label { visible: card.kind === "captions" && win.sheet && win.sheet.files.length > 6; font.pixelSize: 11; secondary: true
                            text: win.sheet && win.sheet.files ? "The newest 6 of " + win.sheet.files.length + ". Or drop any .srt or .vtt on the window." : "" }
                        Repeater { id: capFiles; model: card.kind === "captions" && win.sheet ? win.sheet.files.slice(0, 6) : []
                            Pressable { required property var modelData; width: parent.width; height: 36; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                                onClicked: { var why = Backend.importCaptions(modelData.path, true); if (why) toast.say(why, true); else win.sheet = null }
                                Glyph { x: 8; anchors.verticalCenter: parent.verticalCenter; name: "type"; size: 14 }
                                Label { x: 32; width: parent.width - 180; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; text: modelData.name }
                                Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.where; secondary: true; font.pixelSize: 11 } } } } }
                Column { visible: card.kind === "export"; x: 24; y: 56; width: parent.width - 48; spacing: 10
                    Repeater { model: Backend.presets
                        Pressable { required property var modelData; readonly property bool on: !!(win.sheet && win.sheet.preset === modelData.id); width: parent.width; height: 44; radius: 10
                            color: on ? Qt.alpha(Theme.t.accent, 0.2) : hovered ? Theme.t.hover : "transparent"; border.width: on ? 1 : 0; border.color: Theme.t.accent
                            onClicked: win.sheet = Object.assign({}, win.sheet, { preset: modelData.id })
                            Label { x: 12; y: 5; text: modelData.name; font.weight: Font.DemiBold }
                            Label { x: 12; y: 23; text: modelData.detail; font.pixelSize: 11; secondary: true } } }
                    Row { spacing: 8; visible: !!(win.sheet && ["prores", "m4a", "wav"].indexOf(win.sheet.preset) < 0)
                        Label { text: "Quality"; width: 70; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12 }
                        Chips { width: 380; items: [["high", "High"], ["medium", "Medium"], ["small", "Small file"]]; current: (win.sheet && win.sheet.quality) || ""
                            onChosen: function (id) { win.sheet = Object.assign({}, win.sheet, { quality: id }) } } }
                    Row { spacing: 8; visible: !!(win.sheet && ["m4a", "wav"].indexOf(win.sheet.preset) < 0)
                        Label { text: "Size"; width: 70; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12 }
                        Chips { width: 430; items: [["", "Project's"], ["4k", "4K"], ["1440p", "1440p"], ["1080p", "1080p"], ["720p", "720p"], ["half", "Half"]]; current: (win.sheet && win.sheet.size) || ""
                            onChosen: function (id) { win.sheet = Object.assign({}, win.sheet, { size: id }) } } }
                    Row { objectName: "depthRow"; spacing: 8; visible: !!(win.sheet && ["h265", "av1"].indexOf(win.sheet.preset) >= 0)
                        Label { text: "Colour"; width: 70; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12 }
                        Chips { width: 380; items: [["8", "8-bit"], ["10", "10-bit · no banding in skies"]]; current: String(Backend.exportDepth)
                            onChosen: function (id) { Backend.setProject("depth", Number(id)) } } }
                    Row { spacing: 8; visible: Backend.markedRange.length === 2
                        Label { text: "Make"; width: 70; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12 }
                        Chips { width: 380; current: win.sheet && win.sheet.part === false ? "all" : "part"
                            items: [["part", "The marked part · " + Backend.clockOf((Backend.markedRange[1] || 0) - (Backend.markedRange[0] || 0))], ["all", "All of it"]]
                            onChosen: function (id) { win.sheet = Object.assign({}, win.sheet, { part: id === "part" }) } } }
                    Row { objectName: "chaptersRow"; spacing: 10; height: 34; visible: Backend.chapters.length >= 2 && !(win.sheet && win.sheet.preset === "wav")
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: Backend.chaptersOn; onToggled: function (v) { Backend.setProject("chapters", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 400; wrapMode: Text.WordWrap; font.pixelSize: 12
                            text: Backend.chapters.length + " chapters from the markers: in the video, and as a list for video sites" } }
                    Item { width: 1; height: 4 }
                    Meter { visible: Backend.exporting || Backend.exportShare > 0; width: parent.width; value: Backend.exportShare }
                    Label { visible: Backend.exporting || !!Backend.exported; font.pixelSize: 12; secondary: true
                        text: Backend.exporting ? "Making it: " + Math.round(Backend.exportShare * 100) + "%. You can keep editing; the video is made from the project as it was." : "Saved: " + Backend.exported.split("/").pop() } }
                Row { anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 8
                    Btn { visible: card.kind === "export" && !!Backend.exported && !Backend.exporting; text: "Show in Files"; onClicked: Backend.showExported() }
                    Btn { visible: card.kind === "export" && Backend.exporting; danger: true; text: "Stop"; onClicked: Backend.stopExport() }
                    Btn { id: backBtn; visible: card.kind === "projects" && !!win.sheet.backupsOf; text: "Back"; onClicked: win.relist() }
                    Btn { visible: card.kind === "projects" && !!win.sheet.confirm; text: "Cancel"; onClicked: win.sheet = Object.assign({}, win.sheet, { confirm: "" }) }
                    Btn { objectName: "projTrashBtn"; visible: card.kind === "projects" && !!win.sheet.confirm; danger: true; text: "Move to Trash"; KeyNavigation.tab: card.firstProjectControl; onClicked: win.deleteProject(win.sheet.confirm) }
                    Btn { id: addProject; visible: card.kind === "projects" && !win.sheet.backupsOf && !win.sheet.confirm; text: "New Project"; onClicked: win.newProject() }
                    Btn { visible: !(card.kind === "projects" && !!win.sheet.confirm);
                        KeyNavigation.tab: card.kind === "projects" ? card.firstProjectControl : null; text: card.kind === "export" && Backend.exporting ? "Hide" : card.kind === "newProject" ? "Cancel" : "Done"; onClicked: win.sheet = null }
                    Btn { visible: card.kind === "newProject"; primary: true; text: "Make It";
                        KeyNavigation.tab: card.kind === "newProject" ? projName.input : null; onClicked: win.makeProject(projName.text, win.sheet.from) }
                    Btn { visible: card.kind === "export" && !Backend.exporting; primary: true; text: "Make Video"
                        onClicked: { if (win.sheet.part !== false && Backend.markedRange.length === 2) Backend.exportPart(win.sheet.preset, win.sheet.quality, win.sheet.size)
                                     else Backend.export(win.sheet.preset, win.sheet.quality, win.sheet.size) } } } } }
    ]

    // ================================================================ the library
    // ================================================================ the mixer
    Rectangle { id: mix; objectName: "mixer"; visible: win.mixer; x: 12; y: 64; width: 300; height: win.topH; radius: 16; color: win.glass; border.width: 1; border.color: win.glassLine; clip: true
        Label { x: 16; y: 14; text: "Mixer"; font.pixelSize: 15; font.weight: Font.DemiBold }
        Label { x: 16; y: 34; text: Backend.anySolo ? "Soloed tracks only" : "Every track's level"; font.pixelSize: 11; secondary: true }
        Pressable { anchors { right: parent.right; rightMargin: 10 } y: 12; width: 30; height: 30; radius: 9; onClicked: win.mixer = false
            Glyph { anchors.centerIn: parent; name: "x"; size: 13 } }
        ListView { id: strips; objectName: "strips"; x: 10; y: 58; width: parent.width - 20; height: parent.height - 68; orientation: ListView.Horizontal; spacing: 6; clip: true; boundsBehavior: Flickable.StopAtBounds
            // by number, so a fader being dragged isn't rebuilt each time the project changes
            readonly property var list: Backend.tracks.filter(function (t) { return t.role !== "captions" })
            model: list.length
            delegate: Strip { required property int index; track: strips.list[index] || ({}); height: strips.height } } }
    Rectangle { id: lib; objectName: "library"; visible: !win.mixer; x: 12; y: 64; width: 300; height: win.topH; radius: 16; color: win.glass; border.width: 1; border.color: win.glassLine; clip: true
        Flow { id: binRow; x: 10; y: 10; width: parent.width - 20; spacing: 4
            Seg { anchors.verticalCenter: undefined; text: "All"; on: win.bin === ""; onClicked: win.bin = "" }
            Repeater { model: Backend.bins; Seg { required property string modelData; anchors.verticalCenter: undefined; text: modelData; on: win.bin === modelData; onClicked: win.bin = modelData } } }
        ScrollRail { flick: mediaGrid }
        GridView { id: mediaGrid; objectName: "mediaGrid"; x: 8; y: binRow.height + 18; width: parent.width - 16; height: parent.height - y - 44; clip: true; cellWidth: width / 2; cellHeight: 112
            boundsBehavior: Flickable.StopAtBounds
            model: Backend.media.filter(function (m) { return !win.bin || m.bin === win.bin })
            delegate: Item { id: tile; required property var modelData; width: mediaGrid.cellWidth; height: mediaGrid.cellHeight
                // from the keyboard: Tab to it, Return picks it (then , or . puts it in), Ctrl+Return adds it at the end
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: tile.modelData.name + ", " + (tile.modelData.kind === "image" ? "picture" : tile.modelData.kind === "audio" ? "sound, " + tile.modelData.length : "video, " + tile.modelData.length)
                                 + (tile.modelData.missing ? ", missing" : "") + (win.libPick === tile.modelData.id ? ", picked" : "")
                Keys.onPressed: function (e) {
                    if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && (e.modifiers & Qt.ControlModifier)) { var why = Backend.place(tile.modelData.id, "", -1); if (why) toast.say(why, true); e.accepted = true }
                    else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { win.libPick = tile.modelData.id; e.accepted = true } }
                Rectangle { visible: tile.activeFocus; x: 1; y: 1; width: parent.width - 2; height: 78; radius: 12; color: "transparent"; border.width: 2; border.color: Theme.t.accent; z: 5 }
                Rectangle { x: 4; y: 4; width: parent.width - 8; height: 72; radius: 10; color: Theme.t.dark ? "#0B0D10" : "#E5E7EB"; clip: true
                    border.width: win.libPick === tile.modelData.id ? 2 : 1; border.color: win.libPick === tile.modelData.id ? Theme.t.accent : Theme.t.islandLine
                    Image { anchors.fill: parent; source: tile.modelData.thumb || ""; fillMode: Image.PreserveAspectCrop; visible: !!tile.modelData.thumb; asynchronous: true; opacity: tile.modelData.missing ? 0.35 : 1 }
                    Rectangle { objectName: "missingBadge"; visible: !!tile.modelData.missing; anchors.centerIn: parent; width: missL.width + 14; height: 20; radius: 6; color: Theme.t.danger
                        Label { id: missL; anchors.centerIn: parent; text: "missing"; font.pixelSize: 10; font.weight: Font.DemiBold; color: "#FFFFFF" } }
                    Glyph { anchors.centerIn: parent; visible: !tile.modelData.thumb; size: 24; name: tile.modelData.kind === "audio" ? "music" : tile.modelData.kind === "image" ? "image" : "video"; ink: Theme.t.text_secondary }
                    Rectangle { anchors { right: parent.right; bottom: parent.bottom; margins: 4 } width: durL.width + 8; height: 16; radius: 5; color: "#B0000000"
                        Label { id: durL; anchors.centerIn: parent; text: tile.modelData.kind === "image" ? "still" : tile.modelData.length; font.pixelSize: 9; color: "#FFFFFF" } }
                    Row { anchors { left: parent.left; top: parent.top; margins: 4 } spacing: 3
                        Rectangle { visible: tile.modelData.big; width: 26; height: 16; radius: 4; color: "#B0000000"; Label { anchors.centerIn: parent; text: "4K"; font.pixelSize: 10; font.bold: true; color: "#FFFFFF" } }
                        Rectangle { visible: tile.modelData.proxy || tile.modelData.proxying; width: 40; height: 16; radius: 4; color: tile.modelData.proxy ? "#0E8F63" : "#B0000000"
                            Label { anchors.centerIn: parent; text: tile.modelData.proxy ? "proxy" : "…"; font.pixelSize: 10; color: "#FFFFFF" } } }
                    Rectangle { visible: tile.modelData.used; anchors { left: parent.left; bottom: parent.bottom; margins: 4 } width: 8; height: 8; radius: 4; color: Theme.t.accent } }
                Label { x: 6; y: 80; width: parent.width - 12; elide: Text.ElideMiddle; text: tile.modelData.name; font.pixelSize: 11 }
                // pulled over the timeline it goes there; pulled out of the window, it's dragged on to another app
                MouseArea { id: pullMedia; anchors.fill: parent; acceptedButtons: Qt.LeftButton
                    property point from
                    property bool gone: false
                    readonly property Item tile: parent
                    function ask(ticket) { Backend.dragOut(ticket, tile.modelData.id) }
                    function reset() { enabled = false; enabled = true }
                    function outside(p) { return p.x < 0 || p.y < 0 || p.x >= win.width || p.y >= win.height }
                    Component.onDestruction: if (dragger) dragger.letGo(pullMedia)
                    onCanceled: { win.dragMedia = null; dragger.letGo(pullMedia) }
                    onPressed: function (m) { from = Qt.point(m.x, m.y); gone = false; win.libPick = tile.modelData.id }
                    onPositionChanged: function (m) { if (!gone && Math.abs(m.x - from.x) + Math.abs(m.y - from.y) > 6) { var p = mapToItem(win.contentItem, m.x, m.y)
                        if (outside(p)) { gone = true; win.dragMedia = null; dragger.take(pullMedia); return }
                        win.dragMedia = { id: tile.modelData.id, name: tile.modelData.name, x: p.x, y: p.y } } }
                    onReleased: function (m) { dragger.letGo(pullMedia); if (win.dragMedia) { var p = mapToItem(win.contentItem, m.x, m.y); win.dropMedia(p.x, p.y) } }
                    onDoubleClicked: { var why = Backend.place(tile.modelData.id, "", -1); if (why) toast.say(why, true) } } }
            Column { visible: mediaGrid.count === 0; anchors.centerIn: parent; spacing: 8; width: parent.width - 30
                Label { width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: win.bin && Backend.media.length ? "Nothing in " + win.bin + " yet: All shows everything in the library." : "Drop videos, music and pictures here, or press Import." } } }
        Row { x: 10; anchors { bottom: parent.bottom; bottomMargin: 8 } spacing: 4
            Seg { objectName: "projectsBtn"; visible: !win.libPick; icon: "folder"; text: Backend.missingCount ? "" : "Projects"; tip: "Your projects (Ctrl+O)"; onClicked: win.showProjects() }
            Seg { visible: !win.libPick && !Backend.missingCount; icon: "plus"; text: "Import"; onClicked: win.ask("import", { list: Backend.mediaChoices() }) }
            Seg { visible: !win.libPick && !Backend.missingCount; text: "Make Proxies"; tip: "Light copies of 4K footage, so editing stays smooth"; onClicked: Backend.makeProxies() }
            Seg { objectName: "insertBtn"; visible: !!win.libPick; text: "Insert"; tip: "( , ) Put it in at the playhead; everything after moves along, on every track"; onClicked: win.editIn("insert") }
            Seg { objectName: "overwriteBtn"; visible: !!win.libPick; text: "Overwrite"; tip: "( . ) Put it in at the playhead, over what's there. With In and Out marked, it fills just that stretch"; onClicked: win.editIn("overwrite") }
            Seg { objectName: "editLibBtn"; visible: win.editApp(win.libPick) !== ""; icon: "edit"; tip: "Edit in " + win.editApp(win.libPick) + " (Ctrl+Shift+E). Each time you save, the film has the new version"
                onClicked: win.editElsewhere(win.libPick) }
            Seg { visible: !!win.libPick; icon: "x"; tip: "Done picking"; onClicked: win.libPick = "" }
            // (there with something picked too, shorter: it went whenever a tile was clicked)
            Seg { objectName: "findMissingBtn"; visible: Backend.missingCount > 0; text: win.libPick ? "Find " + Backend.missingCount : "Find " + Backend.missingCount + " Missing"; on: true
                tip: "Look for footage whose files have moved, by name and size, in your folders and drives. Or drop the files on the window"; onClicked: Backend.findMissing() } } }

    // ================================================================ the viewer
    Item { id: viewer; objectName: "viewer"; x: lib.x + lib.width + 12; y: 64; width: insp.x - x - 12; height: win.topH
        Rectangle { id: screen; width: parent.width; height: parent.height - 52; radius: 18; color: "#000000"; clip: true
            Image { id: picture; objectName: "picture"; anchors.fill: parent; anchors.margins: 6; fillMode: Image.PreserveAspectFit; cache: false; smooth: true
                source: demo ? "" : "image://clips/" + Backend.frame }
            // the demo has no footage: draw a calm stand-in so the window can be seen
            Rectangle { visible: demo; anchors.centerIn: parent; width: Math.min(parent.width - 12, (parent.height - 12) * Backend.aspect); height: width / Backend.aspect
                gradient: Gradient { GradientStop { position: 0; color: "#0F2742" } GradientStop { position: 0.55; color: "#1C4F6E" } GradientStop { position: 1; color: "#E8A45C" } }
                Rectangle { x: parent.width * 0.12; y: parent.height * 0.18; width: parent.width * 0.76; height: parent.height * 0.06; radius: height / 2; color: "#5543D9B8"; rotation: -4 }
                Rectangle { x: parent.width * 0.62; y: parent.height * 0.12; width: parent.width * 0.3; height: parent.height * 0.3; radius: 8; color: "#DDEEF2F6"
                    Label { anchors.centerIn: parent; text: "Route map"; color: "#1C4F6E"; font.pixelSize: 11 } }
                Rectangle { x: parent.width * 0.06; y: parent.height * 0.72; width: lowerT.width + 30; height: lowerT.height + 18; color: "#8C000000"
                    Label { id: lowerT; anchors.centerIn: parent; text: "Tromsø, November"; color: "#FFFFFF"; font.pixelSize: Math.max(12, parent.parent.height * 0.055); font.weight: Font.Bold } }
                // the caption under the playhead (the real viewer has it in the picture MLT draws)
                Rectangle { readonly property var cap: Backend.captions.filter(function (c) { return c.at <= Backend.head && Backend.head < c.end })[0]
                    visible: !!cap; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: parent.height * 0.07 }
                    width: capT.width + 28; height: capT.height + 14; radius: 4; color: "#A6000000"
                    Label { id: capT; anchors.centerIn: parent; text: parent.cap ? parent.cap.text : ""; color: "#FFFFFF"; font.pixelSize: Math.max(11, parent.parent.height * 0.045); font.weight: Font.DemiBold } } }
            Label { visible: !demo && Backend.length === 0; anchors.centerIn: parent; color: "#9AA3AF"; text: "Drag footage from the library onto the timeline" }
            Label { objectName: "timelineHint"; visible: !demo && Backend.length === 0 && Backend.media.length > 0; parent: lanes; anchors.centerIn: parent; z: 5; secondary: true; font.pixelSize: 13
                text: "Drag footage here from the library (or pick it, then , to put it in at the playhead)" }
            Label { visible: !Backend.live; anchors { left: parent.left; bottom: parent.bottom; margins: 12 } color: "#9AA3AF"; font.pixelSize: 10; text: "Still frames only: install python3-mlt to play" }
            // where the picture sits on the screen, for following things in it
            Item { id: frameArea; objectName: "frameArea"; anchors.centerIn: parent; width: Math.min(parent.width - 12, (parent.height - 12) * Backend.aspect); height: width / Backend.aspect
                Rectangle { objectName: "trackedBox"; readonly property var b: Backend.trackBox
                    visible: !!b.w && !win.boxing; x: (b.x || 0) * parent.width; y: (b.y || 0) * parent.height; width: (b.w || 0) * parent.width; height: (b.h || 0) * parent.height
                    color: "transparent"; border.width: 2; border.color: "#FACC15"; radius: 3
                    Rectangle { anchors { left: parent.left; bottom: parent.top; bottomMargin: 3 } width: tbL.width + 10; height: 16; radius: 4; color: "#FACC15"
                        Text { id: tbL; anchors.centerIn: parent; text: win.clip.obscure ? "pixelated" : "followed"; font.pixelSize: 9; font.weight: Font.Bold; color: "#2A2000" } } }
                // the clip's shape, to move and size (its place is in the clip's own picture: show it where the clip sits)
                Item { id: shapeBox; objectName: "shapeBox"; anchors.fill: parent; visible: win.hasClip && win.tab === "mask" && !!Backend.shapeNow.on && !win.picking
                    readonly property var sh: Backend.shapeNow
                    readonly property var tr: win.clip.transform || ({ scale: 1, x: 0, y: 0 })
                    property real dx: 0
                    property real dy: 0
                    property real gw: 0
                    property real gh: 0
                    readonly property real sc: tr.scale || 1
                    readonly property real cx: ((sh.x || 0.5) - 0.5) * sc + 0.5 + (tr.x || 0) + dx
                    readonly property real cy: ((sh.y || 0.5) - 0.5) * sc + 0.5 + (tr.y || 0) + dy
                    readonly property real w: Math.max(0.02, (sh.w || 0.5) * sc + gw)
                    readonly property real h: Math.max(0.02, (sh.h || 0.6) * sc + gh)
                    function commit() { Backend.placeShape(win.clip.id, (cx - 0.5 - (tr.x || 0)) / sc + 0.5, (cy - 0.5 - (tr.y || 0)) / sc + 0.5, w / sc, h / sc); dx = 0; dy = 0; gw = 0; gh = 0 }
                    Rectangle { id: shapeEdge; x: (shapeBox.cx - shapeBox.w / 2) * parent.width; y: (shapeBox.cy - shapeBox.h / 2) * parent.height
                        width: shapeBox.w * parent.width; height: shapeBox.h * parent.height; radius: 2
                        color: shapeBox.sh.kind === "rect" ? "#1443D9B8" : "transparent"; border.width: shapeBox.sh.kind === "rect" ? 2 : 0; border.color: "#43D9B8"
                        MouseArea { anchors.fill: parent; cursorShape: Qt.SizeAllCursor; preventStealing: true
                            property point from
                            onPressed: function (m) { from = mapToItem(frameArea, m.x, m.y) }
                            onPositionChanged: function (m) { var p = mapToItem(frameArea, m.x, m.y); shapeBox.dx = (p.x - from.x) / frameArea.width; shapeBox.dy = (p.y - from.y) / frameArea.height }
                            onReleased: shapeBox.commit() }
                        Rectangle { anchors { right: parent.right; bottom: parent.bottom; margins: -7 } width: 14; height: 14; radius: 7; color: "#43D9B8"; border.width: 2; border.color: "#FFFFFF"
                            MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.SizeFDiagCursor; preventStealing: true
                                property point from
                                onPressed: function (m) { from = mapToItem(frameArea, m.x, m.y) }
                                onPositionChanged: function (m) { var p = mapToItem(frameArea, m.x, m.y); shapeBox.gw = 2 * (p.x - from.x) / frameArea.width; shapeBox.gh = 2 * (p.y - from.y) / frameArea.height }
                                onReleased: shapeBox.commit() } } }
                    Canvas { id: shapeLine; visible: shapeBox.sh.kind !== "rect"; x: shapeEdge.x; y: shapeEdge.y; width: shapeEdge.width; height: shapeEdge.height
                        readonly property string kind: shapeBox.sh.kind || "oval"
                        onWidthChanged: requestPaint(); onHeightChanged: requestPaint(); onKindChanged: requestPaint()
                        onPaint: { var c = getContext("2d"); c.reset(); c.strokeStyle = "#43D9B8"; c.fillStyle = "#1443D9B8"; c.lineWidth = 2; c.beginPath()
                            if (kind === "diamond") { c.moveTo(width / 2, 1); c.lineTo(width - 1, height / 2); c.lineTo(width / 2, height - 1); c.lineTo(1, height / 2); c.closePath() }
                            else c.ellipse(1, 1, width - 2, height - 2)
                            c.fill(); c.stroke() } } }
                MouseArea { objectName: "keyPicker"; anchors.fill: parent; enabled: win.picking; visible: win.picking; cursorShape: Qt.CrossCursor
                    onClicked: function (m) { win.picking = false; Backend.pickKeyColour(win.clip.id, m.x / width, m.y / height) }
                    Rectangle { anchors.fill: parent; color: "transparent"; border.width: 2; border.color: "#43D9B8" } }
                MouseArea { objectName: "boxDrawer"; anchors.fill: parent; enabled: win.boxing; visible: win.boxing; cursorShape: Qt.CrossCursor; preventStealing: true
                    property point from
                    property rect r: Qt.rect(0, 0, 0, 0)
                    onPressed: function (m) { from = Qt.point(m.x, m.y); r = Qt.rect(m.x, m.y, 0, 0) }
                    onPositionChanged: function (m) { r = Qt.rect(Math.min(from.x, m.x), Math.min(from.y, m.y), Math.abs(m.x - from.x), Math.abs(m.y - from.y)) }
                    onReleased: { win.boxing = false
                        if (r.width > 6 && r.height > 6) Backend.trackMotion(win.clip.id, r.x / width, r.y / height, r.width / width, r.height / height)
                        r = Qt.rect(0, 0, 0, 0) }
                    Rectangle { anchors.fill: parent; color: "#33000000" }
                    Rectangle { x: parent.r.x; y: parent.r.y; width: parent.r.width; height: parent.r.height; color: "#22FACC15"; border.width: 2; border.color: "#FACC15" } } } }
        Item { y: screen.height + 8; width: parent.width; height: 44
            Text { id: headT; anchors.verticalCenter: parent.verticalCenter; text: Backend.headText; font.family: Theme.t.fontMono; font.pixelSize: 16; color: Theme.t.text }
            Rectangle { objectName: "rateChip"; visible: Backend.rate !== 0 && Backend.rate !== 1; anchors { left: headT.right; leftMargin: 10; verticalCenter: parent.verticalCenter }
                width: rateL.width + 14; height: 22; radius: 7; color: Theme.t.accent
                Label { id: rateL; anchors.centerIn: parent; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.t.onAccent; text: (Backend.rate < 0 ? "◂ " : "") + Math.abs(Backend.rate) + "×" } }
            Row { anchors.centerIn: parent; spacing: 4
                Seg { icon: "prev"; tip: "Previous cut (Up)"; onClicked: Backend.jumpEdit(-1) }
                Seg { text: "◂"; tip: "Back a frame (Left)"; onClicked: Backend.step(-1) }
                Pressable { objectName: "playBtn"; width: 44; height: 44; radius: 22; color: Theme.t.accent; onClicked: Backend.toggle()
                    Glyph { anchors.centerIn: parent; name: Backend.playing ? "pause" : "play"; size: 18; ink: Theme.t.onAccent } }
                Seg { text: "▸"; tip: "On a frame (Right)"; onClicked: Backend.step(1) }
                Seg { icon: "next"; tip: "Next cut (Down)"; onClicked: Backend.jumpEdit(1) } }
            Text { id: lenT; anchors { right: parent.right; verticalCenter: parent.verticalCenter } text: Backend.lengthText; font.family: Theme.t.fontMono; font.pixelSize: 12; color: Theme.t.text_secondary }
            Seg { objectName: "frameBtn"; anchors { right: lenT.left; rightMargin: 10 } icon: "camera"; tip: "Save this frame as a picture, in Pictures/Clips (Ctrl+Shift+S)"; onClicked: Backend.saveFrame() } } }

    // ================================================================ the inspector
    Rectangle { id: insp; objectName: "inspector"; x: parent.width - width - 12; y: 64; width: 330; height: win.topH; radius: 16; color: win.glass; border.width: 1; border.color: win.glassLine; clip: true
        readonly property var tabs: !win.hasClip ? [] : win.clip.kind === "title" ? [["title", "Title"], ["video", "Place"], ["colour", "Colour"]]
                                   : win.clip.kind === "adjust" ? [["colour", "Colour"], ["effects", "Effects"]]
                                   : win.clip.kind === "compound" ? [["video", "Place"], ["colour", "Colour"], ["mask", "Mask"], ["audio", "Sound"]]
                                   : win.multicam ? [["angles", "Angles"], ["video", "Place"], ["colour", "Colour"], ["audio", "Sound"]]
                                   : win.clip.trackKind === "audio" || win.clip.mediaKind === "audio" ? [["audio", "Sound"], ["words", "Words"], ["speed", "Speed"]]
                                   : win.clip.mediaKind === "image" ? [["video", "Place"], ["colour", "Colour"], ["effects", "Effects"], ["mask", "Mask"]]
                                   : [["video", "Place"], ["colour", "Colour"], ["effects", "Effects"], ["mask", "Mask"], ["audio", "Sound"]].concat(win.clip.hasAudio ? [["words", "Words"]] : []).concat([["speed", "Speed"]])
        onTabsChanged: { var ok = false; for (var i = 0; i < tabs.length; i++) if (tabs[i][0] === win.tab) ok = true; if (!ok && tabs.length) win.tab = tabs[0][0] }
        Column { x: 16; y: 14; width: parent.width - 32; spacing: 2
            Label { width: parent.width; elide: Text.ElideRight; text: win.hasClip ? win.clip.name || "Title" : Backend.inside ? "Compound clip" : "Project"; font.pixelSize: 15; font.weight: Font.DemiBold }
            Label { visible: win.hasClip; font.pixelSize: 11; secondary: true
                text: win.hasClip ? win.clip.lengthText + (win.clip.kind === "title" ? "" : win.clip.kind === "compound" ? "  ·  " + win.clip.count + (win.clip.count === 1 ? " clip inside" : " clips inside")
                                    : "  ·  from " + win.clip.sourceText) + (win.clip.speed !== 1 ? "  ·  " + win.clip.speed + "×" : "") + (win.clip.ramped ? "  ·  ramped" : "") : "" } }
        Row { visible: win.hasClip && win.clip.kind === "compound"; anchors { right: parent.right; rightMargin: 14 } y: 14; spacing: 4
            Seg { objectName: "openCompoundBtn"; text: "Open"; tip: "Return: edit inside it"; onClicked: Backend.openCompound(win.clip.id) }
            Seg { text: "Break Apart"; tip: "Back into its clips"; onClicked: Backend.breakApart(win.clip.id) } }
        Flow { id: inspTabs; x: 12; y: 58; width: parent.width - 24; spacing: 2; visible: win.hasClip
            Repeater { model: insp.tabs; Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: win.tab === modelData[0]; onClicked: win.tab = modelData[0] } } }
        ScrollRail { flick: inspScroll }                   // (scrollbars: nothing said that these scroll at all)
        FocusFlick { id: inspScroll; x: 16; y: win.hasClip ? inspTabs.y + inspTabs.height + 10 : 50; width: parent.width - 32; height: parent.height - y - 10; clip: true; contentHeight: inspCol.height + 20
            boundsBehavior: Flickable.StopAtBounds
            Column { id: inspCol; width: parent.width; spacing: 10
                // ---- nothing picked: the project
                Column { visible: !win.hasClip; width: parent.width; spacing: 10
                    // (kept as it's typed, as a title is: it was kept only on Enter, and clicking away lost it)
                    // (the project's folder is renamed on Enter or clicking away, not at every pause in the typing)
                    TextBox { id: filmName; objectName: "filmName"; width: parent.width; text: Backend.name; placeholder: "The film's name"
                        onAccepted: { nameSave.stop(); win.renameOpen(text) }
                        onEdited: nameSave.restart() }
                    Connections { target: filmName.input; function onActiveFocusChanged() { if (!filmName.input.activeFocus && filmName.text.trim() !== "") { nameSave.stop(); win.renameOpen(filmName.text) } } }
                    Timer { id: nameSave; interval: 600; onTriggered: if (filmName.text.trim() !== "") Backend.setProject("name", filmName.text) }
                    Label { text: "SHAPE"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: Backend.sizes.map(function (s) { return [s.id, s.name] }); current: Backend.size; onChosen: function (id) { Backend.setProject("size", id) } }
                    Label { text: "FRAMES A SECOND"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: Backend.rates.map(function (r) { return [r, String(r)] }); current: String(Backend.fps); onChosen: function (id) { Backend.setProject("fps", parseInt(id)) } }
                    Label { text: "SOUND"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Row { spacing: 10; Toggle { on: Backend.duck; onToggled: function (v) { Backend.setProject("duck", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 240; wrapMode: Text.WordWrap; font.pixelSize: 12; text: "Turn the music down while someone talks" } }
                    Knob { visible: Backend.duck; label: "Music under voices"; value: Backend.duckBy; from: -30; to: 0; zero: -12; unit: " dB"; decimals: 0; onMoved: function (v) { Backend.setProject("duckBy", Math.round(v)) } }
                    Row { spacing: 10; Toggle { on: Backend.loudness; onToggled: function (v) { Backend.setProject("loudness", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 240; wrapMode: Text.WordWrap; font.pixelSize: 12; text: "Even out the loudness when making the video (−16 LUFS, right for the web)" } }
                    Label { text: "OTHER EDITORS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Btn { text: "Save as an MLT Project"; onClicked: Backend.saveMlt() }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true; text: "Shotcut opens it as it is; Kdenlive can bring it in." }
                    Label { text: "PROJECTS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Row { spacing: 8
                        Btn { objectName: "newProjectBtn"; text: "New Project…"; onClicked: win.newProject() }
                        Btn { text: "All Projects…"; onClicked: win.showProjects() } } }

                // ---- place: size, position, turn, see-through, crop
                Column { visible: win.hasClip && win.tab === "video"; width: parent.width; spacing: 6
                    Knob { label: "Size"; keyProp: "scale"; value: win.clip.transform ? win.clip.transform.scale : 1; from: 0.05; to: 3; zero: 1; unit: "×"; onMoved: function (v) { Backend.set(win.clip.id, "transform.scale", v) } }
                    Knob { label: "Left – right"; keyProp: "x"; value: win.clip.transform ? win.clip.transform.x : 0; from: -1; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "transform.x", v) } }
                    Knob { label: "Up – down"; keyProp: "y"; value: win.clip.transform ? win.clip.transform.y : 0; from: -1; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "transform.y", v) } }
                    Knob { label: "Turn"; value: win.clip.transform ? win.clip.transform.rotation : 0; from: -180; to: 180; zero: 0; unit: "°"; decimals: 0; onMoved: function (v) { Backend.set(win.clip.id, "transform.rotation", Math.round(v)) } }
                    Knob { label: "See-through"; keyProp: "opacity"; value: win.clip.transform ? win.clip.transform.opacity : 1; from: 0; to: 1; zero: 1; onMoved: function (v) { Backend.set(win.clip.id, "transform.opacity", v) } }
                    Knob { label: "Fade in"; value: win.clip.fadeIn || 0; from: 0; to: 3; zero: 0; unit: " s"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "fadeIn", Math.round(v * 10) / 10) } }
                    Knob { label: "Fade out"; value: win.clip.fadeOut || 0; from: 0; to: 3; zero: 0; unit: " s"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "fadeOut", Math.round(v * 10) / 10) } }
                    Repeater { model: win.clip.kind === "title" ? [] : [["Crop left", 0], ["Crop top", 1], ["Crop right", 2], ["Crop bottom", 3]]
                        Knob { required property var modelData; label: modelData[0]; value: win.clip.transform ? win.clip.transform.crop[modelData[1]] : 0; from: 0; to: 0.45; zero: 0
                            onMoved: function (v) { var c = win.clip.transform.crop.slice(); c[modelData[1]] = Math.round(v * 100) / 100; Backend.set(win.clip.id, "transform.crop", c) } } }
                    Label { visible: !!win.clip.keyTimes && win.clip.keyTimes.length > 0; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: "◆ Keyframes at " + (win.clip.keyTimes || []).map(function (t) { return t.toFixed(1) + " s" }).join(", ") + ". Move the playhead and press ◆ for another." }
                    Label { text: "BETWEEN KEYFRAMES"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 4 }
                    Row { width: parent.width; spacing: 10
                        Canvas { id: easeCurve; width: 54; height: 54
                            property string kind: win.clip.ease || "linear"
                            onKindChanged: requestPaint()
                            function f(u) { var k = kind; if (k === "in") return u * u * u; if (k === "out") return 1 - Math.pow(1 - u, 3)
                                if (k === "inout") return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2; if (k === "hold") return u < 1 ? 0 : 1; return u }
                            onPaint: { var c = getContext("2d"); c.reset(); c.fillStyle = Theme.t.dark ? "#0E1014" : "#F1F2F5"; c.fillRect(0, 0, width, height)
                                c.strokeStyle = "#43D9B8"; c.lineWidth = 2; c.beginPath()
                                for (var i = 0; i <= 40; i++) { var u = i / 40, x = 4 + u * (width - 8), y = height - 4 - f(u) * (height - 8); if (i) c.lineTo(x, y); else c.moveTo(x, y) }
                                c.stroke() } }
                        Chips { objectName: "easeChips"; width: parent.width - 64; items: Backend.eases.map(function (e) { return [e.id, e.name] }); current: win.clip.ease || "linear"
                            onChosen: function (id) { Backend.set(win.clip.id, "ease", id) } } }
                    Label { visible: (win.clip.followable || []).length > 0; text: "FOLLOW"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 4 }
                    Chips { visible: (win.clip.followable || []).length > 0; items: (win.clip.followable || []).map(function (f) { return [f.id, "What was followed in " + f.name] })
                        onChosen: function (id) { var why = Backend.follow(win.clip.id, id); toast.say(why || "It moves with it now: keyframes for left–right and up–down.", !!why) } } }


                // ---- multicam: the angles
                Column { visible: win.multicam && win.tab === "angles"; width: parent.width; spacing: 8
                    Grid { objectName: "angleGrid"; columns: 2; spacing: 8; width: parent.width
                        Repeater { model: win.multicam ? win.clip.angleViews : []
                            Pressable { required property var modelData; required property int index; objectName: "angle" + index
                                width: (parent.width - 8) / 2; height: width * 9 / 16 + 22; radius: 10; color: Theme.t.dark ? "#0B0D10" : "#E5E7EB"
                                readonly property bool live: Backend.angleNow === index
                                border.width: live ? 2 : 1; border.color: live ? "#22D3EE" : Theme.t.islandLine
                                onClicked: Backend.cutTo(win.clip.id, index)
                                Image { x: 3; y: 3; width: parent.width - 6; height: parent.height - 25; source: modelData.thumb || ""; fillMode: Image.PreserveAspectCrop; asynchronous: true; clip: true }
                                Rectangle { x: 7; y: 7; width: 20; height: 20; radius: 6; color: parent.live ? "#22D3EE" : "#B0000000"
                                    Text { anchors.centerIn: parent; text: index + 1; font.pixelSize: 12; font.weight: Font.Bold; color: parent.parent.live ? "#06202A" : "#FFFFFF" } }
                                Label { x: 8; y: parent.height - 19; width: parent.width - 16; elide: Text.ElideMiddle; font.pixelSize: 10; text: modelData.name
                                    + (Math.abs(modelData.offset) > 0.01 ? "  ·  " + (modelData.offset > 0 ? "+" : "") + modelData.offset.toFixed(2) + " s" : "") } } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: "Lined up by their sound. Play, and press 1–" + (win.multicam ? win.clip.angleViews.length : 4) + " (or click an angle) to cut to it at the playhead." }
                    Label { text: "SOUND FROM"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: win.multicam ? win.clip.angleViews.map(function (a, k) { return [k, (k + 1) + "  " + a.name] }) : []; current: String(win.clip.audioAngle || 0)
                        onChosen: function (id) { Backend.setSoundAngle(win.clip.id, parseInt(id)) } }
                    Btn { text: "Flatten into Clips"; onClicked: Backend.flatten(win.clip.id) }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: "Flattening keeps the cuts as ordinary clips, with the sound as a clip of its own." } }
                // ---- colour
                Column { visible: win.hasClip && win.tab === "colour"; width: parent.width; spacing: 6
                    Knob { label: "Exposure"; value: win.clip.colour ? win.clip.colour.exposure : 0; from: -3; to: 3; zero: 0; unit: " stops"; onMoved: function (v) { Backend.set(win.clip.id, "colour.exposure", Math.round(v * 100) / 100) } }
                    Knob { label: "Contrast"; value: win.clip.colour ? win.clip.colour.contrast : 1; from: 0.3; to: 2; zero: 1; onMoved: function (v) { Backend.set(win.clip.id, "colour.contrast", Math.round(v * 100) / 100) } }
                    Knob { label: "Colour strength"; value: win.clip.colour ? win.clip.colour.saturation : 1; from: 0; to: 2.5; zero: 1; onMoved: function (v) { Backend.set(win.clip.id, "colour.saturation", Math.round(v * 100) / 100) } }
                    Knob { label: "Warmth (white balance)"; value: win.clip.colour ? win.clip.colour.temperature : 6500; from: 2500; to: 11000; zero: 6500; unit: " K"; decimals: 0; onMoved: function (v) { Backend.set(win.clip.id, "colour.temperature", Math.round(v / 50) * 50) } }
                    Knob { label: "Tint (green – magenta)"; value: win.clip.colour ? win.clip.colour.tint : 0; from: -1; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "colour.tint", Math.round(v * 100) / 100) } }
                    Row { spacing: 6; topPadding: 6
                        Wheel { label: "Shadows"; at: win.clip.colour ? win.clip.colour.shadows : [0, 0]; onMoved: function (xy) { Backend.set(win.clip.id, "colour.shadows", xy) } }
                        Wheel { label: "Midtones"; at: win.clip.colour ? win.clip.colour.midtones : [0, 0]; onMoved: function (xy) { Backend.set(win.clip.id, "colour.midtones", xy) } }
                        Wheel { label: "Highlights"; at: win.clip.colour ? win.clip.colour.highlights : [0, 0]; onMoved: function (xy) { Backend.set(win.clip.id, "colour.highlights", xy) } } }
                    Label { text: "ONE COLOUR"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 4 }
                    Column { id: rangeBox; objectName: "rangeBox"; width: parent.width; spacing: 6
                        readonly property var r: win.clip.colourRange || ({ on: false, hue: 30, width: 40, shift: 0, sat: 1, light: 0 })
                        Row { spacing: 10; height: 34
                            Toggle { objectName: "rangeToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!rangeBox.r.on; onToggled: function (v) { Backend.set(win.clip.id, "colour.range.on", v) } }
                            Label { anchors.verticalCenter: parent.verticalCenter; width: 230; wrapMode: Text.WordWrap; font.pixelSize: 12; text: "Change one colour and leave the rest (skies, skin, a jacket)" } }
                        Rectangle { visible: !!rangeBox.r.on; width: parent.width; height: 16; radius: 8
                            gradient: Gradient { orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: "#FF3030" } GradientStop { position: 0.1667; color: "#FFFF30" } GradientStop { position: 0.3333; color: "#30FF30" }
                                GradientStop { position: 0.5; color: "#30FFFF" } GradientStop { position: 0.6667; color: "#3030FF" } GradientStop { position: 0.8333; color: "#FF30FF" } GradientStop { position: 1; color: "#FF3030" } }
                            Rectangle { x: Math.max(0, Math.min(parent.width - width, rangeBox.r.hue / 360 * parent.width - width / 2)); width: Math.max(6, rangeBox.r.width / 360 * parent.width); height: parent.height + 6; y: -3
                                radius: 5; color: "transparent"; border.width: 2; border.color: Theme.t.dark ? "#FFFFFF" : "#111111" }
                            MouseArea { anchors.fill: parent; preventStealing: true
                                function put(m) { Backend.set(win.clip.id, "colour.range.hue", Math.round(Math.max(0, Math.min(1, m.x / width)) * 360)) }
                                onPressed: function (m) { put(m) } onPositionChanged: function (m) { if (pressed) put(m) } } }
                        Chips { visible: !!rangeBox.r.on; width: parent.width; current: String(rangeBox.r.hue)
                            items: [[0, "Reds"], [30, "Oranges"], [55, "Yellows"], [120, "Greens"], [185, "Cyans"], [220, "Blues"], [275, "Purples"], [320, "Pinks"]]
                            onChosen: function (id) { Backend.set(win.clip.id, "colour.range.hue", parseFloat(id)) } }
                        Knob { visible: !!rangeBox.r.on; label: "How wide a range"; value: rangeBox.r.width; from: 5; to: 180; zero: 40; unit: "°"; decimals: 0
                            onMoved: function (v) { Backend.set(win.clip.id, "colour.range.width", Math.round(v)) } }
                        Knob { visible: !!rangeBox.r.on; label: "Turn it to another colour"; value: rangeBox.r.shift; from: -180; to: 180; zero: 0; unit: "°"; decimals: 0
                            onMoved: function (v) { Backend.set(win.clip.id, "colour.range.shift", Math.round(v)) } }
                        Knob { visible: !!rangeBox.r.on; label: "Its colour strength"; value: rangeBox.r.sat; from: 0; to: 3; zero: 1
                            onMoved: function (v) { Backend.set(win.clip.id, "colour.range.sat", Math.round(v * 100) / 100) } }
                        Knob { visible: !!rangeBox.r.on; label: "Lighter or darker"; value: rangeBox.r.light; from: -1; to: 1; zero: 0
                            onMoved: function (v) { Backend.set(win.clip.id, "colour.range.light", Math.round(v * 100) / 100) } } }
                    Label { text: "LOOK (LUT)"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: [["", "None"]].concat(Backend.lutChoices().map(function (l) { return [l.path, l.name] })); current: win.clip.colour ? win.clip.colour.lut : ""
                        onChosen: function (id) { Backend.set(win.clip.id, "colour.lut", id) } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: ".cube files in Videos/LUTs, Downloads or Documents appear here." }
                    Label { visible: (win.clip.others || []).length > 0; text: "MATCH ANOTHER SHOT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 4 }
                    Label { visible: (win.clip.others || []).length > 0; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: win.clip.colour && win.clip.colour.match !== undefined ? "Matched. The grade above goes on top of the match." : "Its light and colour made to sit like the shot you pick, before any grading." }
                    Chips { objectName: "matchChips"; visible: (win.clip.others || []).length > 0; items: (win.clip.others || []).map(function (o) { return [o.id, o.name + " (" + o.at + ")"] })
                        current: win.clip.colour && win.clip.colour.matchTo ? win.clip.colour.matchTo : ""; onChosen: function (id) { Backend.matchColour(win.clip.id, id) } }
                    Btn { visible: !!(win.clip.colour && win.clip.colour.match !== undefined); text: "Take Away the Match"; onClicked: Backend.clearMatch(win.clip.id) }
                    Item { width: 1; height: 4 }
                    Row { width: parent.width; spacing: 6
                        Label { text: "CURVES"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                        Item { width: parent.width - 220; height: 1 }
                        Repeater { model: [["rgb", "All", Theme.t.text], ["r", "R", "#FF5A4F"], ["g", "G", "#3DDC6E"], ["b", "B", "#4D8DFF"]]
                            Pressable { required property var modelData; width: 30; height: 22; radius: 6; color: curvePad.ch === modelData[0] ? Qt.rgba(1, 1, 1, Theme.t.dark ? 0.14 : 0) : "transparent"
                                border.width: curvePad.ch === modelData[0] ? 1 : 0; border.color: modelData[2]; onClicked: curvePad.ch = modelData[0]
                                Text { anchors.centerIn: parent; text: modelData[1]; color: modelData[2]; font.pixelSize: 10; font.weight: Font.Bold } } } }
                    CurvePad { id: curvePad; objectName: "curvePad"
                        property string ch: "rgb"
                        readonly property var all: win.clip.colour && win.clip.colour.curves ? win.clip.colour.curves : ({})
                        points: all[ch] || [[0, 0], [1, 1]]
                        ink: ({ rgb: Theme.t.text, r: "#FF5A4F", g: "#3DDC6E", b: "#4D8DFF" })[ch]
                        onChanged: function (pts) { var c = Object.assign({}, curvePad.all); c[curvePad.ch] = pts; Backend.set(win.clip.id, "colour.curves", c) } }
                    Item { width: parent.width; height: Math.max(curveHint.height, 14)
                        Label { id: curveHint; width: parent.width - 52; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: "Click to add a point and drag it; double-click a point to take it away." }
                        Label { anchors.right: parent.right; text: "Reset"; font.pixelSize: 11; color: Theme.t.accent
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: Backend.set(win.clip.id, "colour.curves", ({})) } } }
                    Label { text: "SCOPES"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Row { spacing: 4
                        Seg { text: "Waveform"; onClicked: Backend.scope("waveform") }
                        Seg { text: "Vectorscope"; onClicked: Backend.scope("vectorscope") }
                        Seg { text: "Histogram"; onClicked: Backend.scope("histogram") } }
                    Image { id: scopeImg; source: Backend.scopeUrl; width: parent.width; height: source != "" ? width * sourceSize.height / Math.max(1, sourceSize.width) : 0; cache: false; fillMode: Image.PreserveAspectFit } }

                // ---- mask: green screen and shapes
                Column { objectName: "maskTab"; visible: win.hasClip && win.tab === "mask"; width: parent.width; spacing: 6
                    readonly property var key: win.clip.key || ({ on: false, colour: "#1EC828", strength: 0.35, soft: 0.2, spill: 0.5 })
                    readonly property var shape: win.clip.shape || ({ on: false, kind: "oval", x: 0.5, y: 0.5, w: 0.5, h: 0.6, soft: 0.15, use: "cut" })
                    Label { text: "GREEN OR BLUE SCREEN"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Row { spacing: 10; height: 34
                        Toggle { objectName: "keyToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.key.on
                            onToggled: function (v) { if (v && !parent.parent.key.colour && win.clip.kind !== "compound") Backend.findKey(win.clip.id); else Backend.set(win.clip.id, "key.on", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Key out the screen behind them"; font.pixelSize: 12 } }
                    Row { spacing: 6; height: 34
                        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 28; height: 28; radius: 8; color: parent.parent.key.colour || "#1EC828"; border.width: 1; border.color: Theme.t.islandLine }
                        Btn { objectName: "findKeyBtn"; visible: win.clip.kind !== "compound"; text: "Find It"; onClicked: Backend.findKey(win.clip.id) }
                        Btn { objectName: "pickKeyBtn"; text: win.picking ? "Click the screen…" : "Pick in the Picture"; primary: win.picking
                            onClicked: { win.picking = !win.picking; if (win.picking) toast.say("Click the screen's colour in the picture", false) } } }
                    Knob { visible: !!parent.key.on; label: "How much is keyed"; value: parent.key.strength; from: 0; to: 1; zero: 0.35
                        onMoved: function (v) { Backend.set(win.clip.id, "key.strength", Math.round(v * 100) / 100) } }
                    Knob { visible: !!parent.key.on; label: "Soft edge"; value: parent.key.soft; from: 0; to: 1; zero: 0.2
                        onMoved: function (v) { Backend.set(win.clip.id, "key.soft", Math.round(v * 100) / 100) } }
                    Knob { visible: !!parent.key.on; label: "Take away the screen's glow on them"; value: parent.key.spill; from: 0; to: 1; zero: 0.5
                        onMoved: function (v) { Backend.set(win.clip.id, "key.spill", Math.round(v * 100) / 100) } }
                    Row { visible: !!parent.key.on; spacing: 10; height: 34
                        Toggle { objectName: "matteToggle"; anchors.verticalCenter: parent.verticalCenter; on: Backend.matte === win.clip.id; onToggled: function (v) { Backend.showMatte(win.clip.id, v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 230; wrapMode: Text.WordWrap; text: "Show the matte: white stays, black goes"; font.pixelSize: 12 } }
                    Label { text: "SHAPE"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 6 }
                    Row { spacing: 10; height: 34
                        Toggle { objectName: "shapeToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.shape.on; onToggled: function (v) { Backend.setShape(win.clip.id, v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Use a shape"; font.pixelSize: 12 } }
                    Chips { visible: !!parent.shape.on; items: Backend.shapes.map(function (x) { return [x.id, x.name] }); current: parent.shape.kind || "oval"
                        onChosen: function (id) { Backend.set(win.clip.id, "shape.kind", id) } }
                    Chips { objectName: "shapeUse"; visible: !!parent.shape.on; items: [["cut", "Show only what's inside"], ["colour", "Colour only inside"]]; current: parent.shape.use || "cut"
                        onChosen: function (id) { Backend.set(win.clip.id, "shape.use", id) } }
                    Label { visible: !!parent.shape.on; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: parent.shape.use === "colour" ? "The Colour tab's grading only reaches inside the shape (a power window)." : "Outside the shape is see-through: what's under it shows." }
                    Knob { visible: !!parent.shape.on; label: "Width"; value: parent.shape.w; from: 0.02; to: 1.5; zero: 0.5; onMoved: function (v) { Backend.placeShape(win.clip.id, parent.shape.x, parent.shape.y, v, parent.shape.h) } }
                    Knob { visible: !!parent.shape.on; label: "Height"; value: parent.shape.h; from: 0.02; to: 1.5; zero: 0.6; onMoved: function (v) { Backend.placeShape(win.clip.id, parent.shape.x, parent.shape.y, parent.shape.w, v) } }
                    Knob { visible: !!parent.shape.on; label: "Soft edge"; value: parent.shape.soft; from: 0; to: 1; zero: 0.15; onMoved: function (v) { Backend.set(win.clip.id, "shape.soft", Math.round(v * 100) / 100) } }
                    Row { visible: !!parent.shape.on; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.shape.invert; onToggled: function (v) { Backend.set(win.clip.id, "shape.invert", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "The other way round (outside it)"; font.pixelSize: 12 } }
                    Row { visible: !!parent.shape.on && !!win.clip.tracked; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.shape.follow; onToggled: function (v) { Backend.followShape(win.clip.id, v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 230; wrapMode: Text.WordWrap; text: "Go with what's followed (Effects)"; font.pixelSize: 12 } }
                    Label { visible: !!parent.shape.on; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: "Drag the shape in the picture to move it, and its corner to size it." } }

                // ---- effects
                Column { visible: win.hasClip && win.tab === "effects"; width: parent.width; spacing: 6
                    Label { visible: win.clip.kind === "adjust"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: "These change everything under the layer, from where it starts to where it ends." }
                    Knob { id: steadyKnob; objectName: "steadyKnob"; visible: win.clip.kind !== "adjust"; label: "Steady shaky footage"; value: win.clip.effects ? (win.clip.effects.stabilise || 0) : 0; from: 0; to: 1; zero: 0
                        property real want: -1
                        property string forClip: ""          // (the clip it was dragged on: picking another meanwhile doesn't move it there)
                        onMoved: function (v) { want = Math.round(v * 20) / 20; forClip = win.clip.id; steadyCommit.restart() }
                        Timer { id: steadyCommit; interval: 500; onTriggered: { Backend.stabilise(steadyKnob.forClip, steadyKnob.want); steadyKnob.want = -1 } } }
                    Row { visible: win.hasClip && (win.clip.effects && win.clip.effects.stabilise > 0); spacing: 8; width: parent.width
                        readonly property var share: Backend.steadying[win.clip.id]
                        Meter { visible: parent.share !== undefined; width: 90; value: parent.share || 0; anchors.verticalCenter: parent.verticalCenter }
                        Label { width: parent.width - 100; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; anchors.verticalCenter: parent.verticalCenter
                            text: parent.share !== undefined ? "Steadying carefully: " + Math.round(parent.share * 100) + "%. A quick version plays meanwhile." : "Steadied. Stronger follows the camera's path less closely, and zooms in a little more." } }
                    Knob { label: "Blur"; value: win.clip.effects ? win.clip.effects.blur : 0; from: 0; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "effects.blur", Math.round(v * 100) / 100) } }
                    Knob { label: "Sharpen"; value: win.clip.effects ? win.clip.effects.sharpen : 0; from: 0; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "effects.sharpen", Math.round(v * 100) / 100) } }
                    Knob { label: "Vignette"; value: win.clip.effects ? win.clip.effects.vignette : 0; from: 0; to: 1; zero: 0; onMoved: function (v) { Backend.set(win.clip.id, "effects.vignette", Math.round(v * 100) / 100) } }
                    Repeater { model: [["bw", "Black and white"], ["flipH", "Mirror left to right"], ["flipV", "Upside down"], ["videoNoise", "Clean up grain"]]
                        Row { required property var modelData; spacing: 10; height: 34
                            Toggle { anchors.verticalCenter: parent.verticalCenter; on: win.clip.effects ? !!win.clip.effects[modelData[0]] : false; onToggled: function (v) { Backend.set(win.clip.id, "effects." + modelData[0], v) } }
                            Label { anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; font.pixelSize: 12 } } }
                    Label { text: "FOLLOW SOMETHING THAT MOVES"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 6 }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: win.clip.tracked ? "Followed from where it was drawn. Pixelate it, or put a title on it that moves with it."
                                               : "Put the playhead where it's clearly seen, then draw a box round it in the picture." }
                    Btn { objectName: "drawBoxBtn"; text: win.boxing ? "Drawing… (Esc to stop)" : win.clip.tracked ? "Follow Something Else" : "Draw a Box Round It"; primary: !win.clip.tracked
                        onClicked: { win.boxing = !win.boxing; if (win.boxing) toast.say("Drag a box round it in the picture", false) } }
                    Row { visible: !!win.clip.tracked; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: !!win.clip.obscure; onToggled: function (v) { Backend.setObscure(win.clip.id, v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Pixelate it (faces, number plates)"; font.pixelSize: 12 } }
                    Row { visible: !!win.clip.tracked; spacing: 6
                        Btn { text: "Add a Title on It"; onClicked: { if (Backend.addFollower(win.clip.id)) win.tab = "title" } }
                        Btn { text: "Forget It"; onClicked: Backend.clearTracking(win.clip.id) } } }

                // ---- sound
                Column { visible: win.hasClip && win.tab === "audio"; width: parent.width; spacing: 6
                    Label { visible: !win.clip.hasAudio; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; text: "This clip has no sound." }
                    Knob { visible: !!win.clip.hasAudio; label: "Volume"; keyProp: "volume"; value: win.clip.volume || 0; from: -40; to: 12; zero: 0; unit: " dB"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "volume", Math.round(v * 10) / 10) } }
                    Knob { visible: !!win.clip.hasAudio && win.clip.trackKind === "audio"; label: "Fade in"; value: win.clip.fadeIn || 0; from: 0; to: 5; zero: 0; unit: " s"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "fadeIn", Math.round(v * 10) / 10) } }
                    Knob { visible: !!win.clip.hasAudio && win.clip.trackKind === "audio"; label: "Fade out"; value: win.clip.fadeOut || 0; from: 0; to: 5; zero: 0; unit: " s"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "fadeOut", Math.round(v * 10) / 10) } }
                    Row { visible: !!win.clip.hasAudio; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: !!win.clip.mute; onToggled: function (v) { Backend.set(win.clip.id, "mute", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Silent"; font.pixelSize: 12 } }
                    Row { visible: !!win.clip.hasAudio; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: !!win.clip.denoise; onToggled: function (v) { Backend.set(win.clip.id, "denoise", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Clean up background noise"; font.pixelSize: 12 } }
                    Item { visible: !!win.clip.hasAudio; width: parent.width; height: 22
                        Label { y: 8; text: "SOUND EFFECTS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                        Label { anchors.right: parent.right; y: 6; text: "Reset"; font.pixelSize: 11; color: Theme.t.accent; visible: Object.keys(win.clip.sound || {}).length > 0
                            MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: Backend.set(win.clip.id, "sound", ({})) } } }
                    Row { visible: !!win.clip.hasAudio; spacing: 10; height: 34
                        Toggle { objectName: "voiceToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!(win.clip.sound || {}).voice; onToggled: function (v) { Backend.set(win.clip.id, "sound.voice", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 230; wrapMode: Text.WordWrap; text: "Clear voice (no rumble, a little presence, an even level)"; font.pixelSize: 12 } }
                    Knob { visible: !!win.clip.hasAudio; label: "Even out loudness (compressor)"; value: (win.clip.sound || {}).comp || 0; from: 0; to: 1; zero: 0
                        onMoved: function (v) { Backend.set(win.clip.id, "sound.comp", Math.round(v * 100) / 100) } }
                    Repeater { model: win.clip.hasAudio ? [["low", "Low (bass)"], ["mid", "Middle"], ["high", "High (treble)"]] : []
                        Knob { required property var modelData; label: modelData[1]; value: ((win.clip.sound || {}).eq || {})[modelData[0]] || 0; from: -12; to: 12; zero: 0; unit: " dB"; decimals: 1
                            onMoved: function (v) { Backend.set(win.clip.id, "sound.eq." + modelData[0], Math.round(v * 2) / 2) } } }
                    Knob { visible: !!win.clip.hasAudio; label: "Echo"; value: (win.clip.sound || {}).echo || 0; from: 0; to: 1; zero: 0
                        onMoved: function (v) { Backend.set(win.clip.id, "sound.echo", Math.round(v * 100) / 100) } }
                    Label { visible: !!win.clip.hasAudio && win.clip.kind === "media"; text: "THE BEAT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 6 }
                    Label { visible: !!win.clip.hasAudio && win.clip.kind === "media"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: win.clip.bpm ? win.clip.bpm + " beats a minute, marked on the clip (taller on each bar). Cuts and clips snap to them."
                                           : "Mark the music's beat on the clip, to cut to it." }
                    Row { visible: !!win.clip.hasAudio && win.clip.kind === "media"; spacing: 6
                        Btn { objectName: "beatBtn"; text: win.clip.bpm ? "Listen Again" : "Mark the Beat"; onClicked: Backend.markBeats(win.clip.id) }
                        Btn { visible: !!win.clip.bpm; text: "Take Them Away"; onClicked: Backend.clearBeats(win.clip.id) } } }

                // ---- speed
                Column { objectName: "speedTab"; visible: win.hasClip && win.tab === "speed"; width: parent.width; spacing: 8
                    readonly property var segs: win.clip.segments || []
                    readonly property int segAt: { for (var i = 0; i < segs.length; i++) if (segs[i].k === win.segment) return i; return 0 }
                    readonly property var seg: segs[segAt] || ({ k: 0, speed: win.clip.speed || 1 })
                    Label { visible: !!win.clip.ramped; text: "STRETCH " + (parent.segAt + 1) + " OF " + parent.segs.length; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: [[0.1, "10%"], [0.25, "¼×"], [0.5, "½×"], [0.75, "¾×"], [1, "1×"], [1.5, "1½×"], [2, "2×"], [4, "4×"], [8, "8×"]]
                        current: String(win.clip.ramped ? parent.seg.speed : (win.clip.speed || 1))
                        onChosen: function (id) { if (win.clip.ramped) Backend.setSegmentSpeed(win.clip.id, parent.seg.k, parseFloat(id)); else Backend.set(win.clip.id, "speed", parseFloat(id)) } }
                    Row { spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: win.clip.keepPitch !== false; onToggled: function (v) { Backend.set(win.clip.id, "keepPitch", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Keep voices sounding natural"; font.pixelSize: 12 } }
                    Row { objectName: "reverseRow"; visible: !win.clip.ramped && (win.clip.mediaKind === "video" || win.clip.mediaKind === "audio"); spacing: 10; height: 34
                        Toggle { objectName: "reverseToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!win.clip.reverse; onToggled: function (v) { Backend.set(win.clip.id, "reverse", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Play it backwards"; font.pixelSize: 12 } }
                    Label { visible: win.clip.mediaKind === "video"; text: "SPEED RAMP"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 6 }
                    Label { visible: win.clip.mediaKind === "video"; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: win.clip.ramped ? "Pick a stretch, then its speed above. The bar under the clip shows them: orange slower, blue faster, red held."
                                              : "Split the speed at the playhead to give the rest of the clip a speed of its own; split again for a stretch in between." }
                    Row { visible: win.clip.mediaKind === "video"; spacing: 6
                        Btn { objectName: "splitSpeedBtn"; text: "Split Speed Here"; onClicked: { var k = Backend.splitSpeed(win.clip.id); if (k >= 0) win.segment = k } }
                        Btn { objectName: "holdBtn"; text: "Hold This Frame"; onClicked: Backend.holdFrame(win.clip.id) } }
                    Flow { visible: !!win.clip.ramped; width: parent.width; spacing: 4
                        Repeater { model: parent.parent.segs
                            Seg { required property var modelData; required property int index; anchors.verticalCenter: undefined; on: modelData.k === win.segment
                                text: (index + 1) + " · " + win.speedLabel(modelData.speed); onClicked: { win.segment = modelData.k; Backend.seek(win.clip.at + modelData.from + 0.01) } } } }
                    Row { visible: !!win.clip.ramped; spacing: 10; height: 34
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: win.clip.rampSmooth !== false; onToggled: function (v) { Backend.set(win.clip.id, "rampSmooth", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Glide from one speed to the next"; font.pixelSize: 12 } }
                    Row { objectName: "smoothRow"; visible: win.clip.smooth !== undefined && !win.clip.ramped && !win.clip.reverse; spacing: 10; height: 34
                        Toggle { objectName: "smoothToggle"; anchors.verticalCenter: parent.verticalCenter; on: win.clip.smooth !== "off"; onToggled: function (v) { Backend.smoothSlow(win.clip.id, v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 230; wrapMode: Text.WordWrap; font.pixelSize: 12; text: "Smooth slow motion (works out the pictures in between)" } }
                    Row { visible: win.clip.smooth !== undefined && win.clip.smooth !== "off" && !win.clip.ramped; spacing: 8; width: parent.width
                        readonly property var share: Backend.smoothing[win.clip.id]
                        Meter { visible: parent.share !== undefined; width: 90; value: parent.share || 0; anchors.verticalCenter: parent.verticalCenter }
                        Label { width: parent.width - (parent.share !== undefined ? 100 : 0); wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; anchors.verticalCenter: parent.verticalCenter
                            text: parent.share !== undefined ? "Working out the pictures in between: " + Math.round(parent.share * 100) + "%. It plays as it was meanwhile."
                                : win.clip.smooth === "even" ? "Slow the clip down and the pictures in between are worked out."
                                : win.clip.smooth === "stale" ? "Trimmed past what was worked out, or steadied since: it plays as it was."
                                : "Smooth: a new picture every frame. Fast movement can smear a little at its edges." } }
                    Btn { visible: win.clip.smooth === "stale"; text: "Work Them Out Again"; onClicked: Backend.smoothAgain(win.clip.id) }
                    Repeater { model: win.clip.holdsView || []
                        Knob { required property var modelData; label: "Held at " + modelData.at.toFixed(1) + " s, for"; value: modelData.length; from: 0; to: 10; zero: 2; unit: " s"; decimals: 1
                            onMoved: function (v) { Backend.setHold(win.clip.id, modelData.k, Math.round(v * 10) / 10) } } }
                    Row { visible: !!win.clip.ramped; spacing: 6
                        Btn { visible: parent.parent.seg.k > 0; text: "Join With the One Before"; onClicked: { Backend.removeSpeedChange(win.clip.id, parent.parent.seg.k); win.segment = 0 } }
                        Btn { text: "Back to One Speed"; onClicked: { Backend.clearRamp(win.clip.id); win.segment = 0 } } } }

                // ---- words: what's said, to cut by
                Column { id: wordsTab; objectName: "wordsTab"; visible: win.hasClip && win.tab === "words"; width: parent.width; spacing: 8
                    readonly property var list: visible && win.clip.heard ? Backend.wordsOf(win.clip.id) : []
                    readonly property int fillers: { var n = 0; for (var i = 0; i < list.length; i++) if (list[i].filler) n++; return n }
                    property var sel: ({})
                    property int anchor: -1
                    property int cursor: -1                // the word the keyboard is on
                    readonly property int picked: Object.keys(sel).length
                    Connections { target: win; function onClipChanged() { wordsTab.sel = ({}); wordsTab.anchor = -1; wordsTab.cursor = -1 } }
                    // the word being said, worked out four times a second by halving (each tile watched the playhead
                    // itself, every frame: thousands of bindings a frame on a long talk)
                    property int nowIdx: -1
                    Timer { interval: 250; repeat: true; running: wordsTab.visible && wordsTab.list.length > 0; triggeredOnStart: true
                        onTriggered: { var l = wordsTab.list, h = Backend.head, lo = 0, hi = l.length - 1, k = -1
                            while (lo <= hi) { var mid = (lo + hi) >> 1; if (l[mid].at <= h) { k = mid; lo = mid + 1 } else hi = mid - 1 }
                            wordsTab.nowIdx = k >= 0 && h < l[k].end ? k : -1 } }
                    function pickWord(index, shift) {
                        var s = shift && wordsTab.anchor >= 0 ? Object.assign({}, wordsTab.sel) : ({})
                        if (shift && wordsTab.anchor >= 0) { var a = Math.min(wordsTab.anchor, index), b = Math.max(wordsTab.anchor, index); for (var k = a; k <= b; k++) s[wordsTab.list[k].i] = true }
                        else { s[wordsTab.list[index].i] = true; wordsTab.anchor = index; Backend.seek(wordsTab.list[index].at) }
                        wordsTab.sel = s; wordsTab.cursor = index }
                    Label { text: "WHAT'S SAID"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Label { visible: !win.clip.heard; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                        text: win.clip.hearing ? "Listening, word by word…" : "Write down what's said in this footage, every word with its time. Then cut words out by clicking them, like editing text. It's all done on this computer." }
                    Btn { objectName: "listenBtn"; visible: !win.clip.heard; enabled: !win.clip.hearing; primary: true; text: win.clip.hearing ? "Listening…" : "Write Down What's Said"
                        onClicked: Backend.listenWords(win.clip.id) }
                    // the keyboard: Left and Right go word by word (Shift picks as it goes), Delete cuts what's picked
                    Flow { id: wordFlow; objectName: "wordFlow"; visible: !!win.clip.heard; width: parent.width; spacing: 3; activeFocusOnTab: true
                        Accessible.role: Accessible.List; Accessible.name: "What's said, word by word"
                        Keys.onPressed: function (e) {
                            var n = wordsTab.list.length
                            if (!n) return
                            if (e.key === Qt.Key_Right || e.key === Qt.Key_Left) {
                                var to = Math.max(0, Math.min(n - 1, (wordsTab.cursor < 0 ? 0 : wordsTab.cursor + (e.key === Qt.Key_Right ? 1 : -1))))
                                wordsTab.pickWord(to, (e.modifiers & Qt.ShiftModifier) !== 0); e.accepted = true
                            } else if ((e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) && wordsTab.picked > 0) {
                                Backend.cutWords(win.clip.id, Object.keys(wordsTab.sel).map(Number)); wordsTab.sel = ({}); e.accepted = true
                            } }
                        Repeater { model: wordsTab.list
                            Rectangle { required property var modelData; required property int index
                                readonly property bool on: wordsTab.sel[modelData.i] === true
                                readonly property bool now: index === wordsTab.nowIdx
                                width: wt.implicitWidth + 8; height: 22; radius: 5
                                color: on ? Qt.alpha(Theme.t.danger, 0.35) : modelData.filler ? Qt.alpha(Theme.t.caution, 0.22) : now ? Qt.alpha(Theme.t.accent, 0.25) : "transparent"
                                border.width: now || (wordFlow.activeFocus && index === wordsTab.cursor) ? 1 : 0; border.color: Theme.t.accent
                                Accessible.role: Accessible.ListItem; Accessible.name: modelData.w + (on ? ", picked" : "") + (modelData.filler ? ", filler" : "")
                                Text { id: wt; anchors.centerIn: parent; text: modelData.w; font.pixelSize: 13; color: Theme.t.text; font.strikeout: parent.on }
                                MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton
                                    onClicked: function (m) {
                                        var s = Object.assign({}, wordsTab.sel)
                                        if ((m.modifiers & Qt.ShiftModifier) && wordsTab.anchor >= 0) {
                                            var a = Math.min(wordsTab.anchor, index), b = Math.max(wordsTab.anchor, index)
                                            for (var k = a; k <= b; k++) s[wordsTab.list[k].i] = true
                                        } else if (m.modifiers & Qt.ControlModifier) {
                                            if (s[modelData.i]) delete s[modelData.i]; else s[modelData.i] = true
                                            wordsTab.anchor = index
                                        } else {
                                            s = ({}); s[modelData.i] = true; wordsTab.anchor = index
                                            Backend.seek(modelData.at)
                                        }
                                        wordsTab.sel = s } } } } }
                    Label { visible: !!win.clip.heard; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: "Click a word to go to it; Shift-click to pick up to it, Ctrl-click to pick more. Or Tab to the words: Left and Right go word by word, Shift picks, Delete cuts. Filler words are marked in amber." }
                    Row { visible: !!win.clip.heard; spacing: 6
                        Btn { objectName: "cutWordsBtn"; enabled: wordsTab.picked > 0; danger: true; text: wordsTab.picked > 0 ? "Cut " + wordsTab.picked + (wordsTab.picked === 1 ? " Word" : " Words") : "Cut Words"
                            onClicked: { Backend.cutWords(win.clip.id, Object.keys(wordsTab.sel).map(Number)); wordsTab.sel = ({}) } }
                        Btn { objectName: "cutFillersBtn"; enabled: wordsTab.fillers > 0; text: wordsTab.fillers > 0 ? "Cut the Ums (" + wordsTab.fillers + ")" : "No Ums"
                            onClicked: Backend.cutFillers(win.clip.id) } } }

                // ---- title
                Column { visible: win.hasClip && win.tab === "title"; width: parent.width; spacing: 8
                    TextBox { id: titleText; name: "Title text"; width: parent.width; lines: 3; many: win.clip.text || ""; onEdited: { titleSave.forClip = win.clip.id; titleSave.words = many; titleSave.restart() } }
                    // (the title and words as typed, kept with it: picking another clip within the moment wrote them there)
                    Timer { id: titleSave; interval: 400; property string forClip: ""; property string words: ""; onTriggered: Backend.set(forClip, "text", words) }
                    // (the style in use is marked, from where the title sits; choosing it again leaves your size and the rest alone)
                    Chips { items: Backend.titleStyles.map(function (s) { return [s.id, s.name] })
                        current: win.clip.style ? ({ lower: "lower", centre: "centre", top: "top", bottom: "caption" })[win.clip.style.place] || "" : ""
                        onChosen: function (id) { if (id === current) return; var st = Object.assign({}, win.clip.style, { place: { lower: "lower", centre: "centre", top: "top", caption: "bottom" }[id], size: { lower: 54, centre: 110, top: 72, caption: 46 }[id], box: id === "lower" || id === "caption", align: id === "lower" ? "left" : "centre" }); Backend.set(win.clip.id, "style", st) } }
                    Knob { label: "Letter size"; value: win.clip.style ? win.clip.style.size : 54; from: 16; to: 200; zero: 54; decimals: 0; onMoved: function (v) { Backend.set(win.clip.id, "style.size", Math.round(v)) } }
                    Knob { label: "On screen for"; value: win.clip.length || 4; from: 0.5; to: 20; zero: 4; unit: " s"; decimals: 1; onMoved: function (v) { Backend.set(win.clip.id, "length", Math.round(v * 10) / 10) } }
                    Chips { items: [["left", "Left"], ["centre", "Centre"], ["right", "Right"]]; current: win.clip.style ? win.clip.style.align : ""; onChosen: function (id) { Backend.set(win.clip.id, "style.align", id) } }
                    Chips { items: [["top", "Top"], ["centre", "Middle"], ["lower", "Lower third"], ["bottom", "Bottom"]]; current: win.clip.style ? win.clip.style.place : ""; onChosen: function (id) { Backend.set(win.clip.id, "style.place", id) } }
                    // the font: those installed of a short list, or any installed family looked up by name
                    readonly property string titleFont: win.clip.style && win.clip.style.font ? win.clip.style.font : "Inter"
                    readonly property var fonts: visible ? Backend.allFonts : []      // (fontconfig asked only once a title's inspector opens)
                    Label { width: parent.width; elide: Text.ElideRight; text: "Font · " + parent.titleFont; font.pixelSize: 12 }
                    Chips { objectName: "fontChips"; items: parent.visible ? Backend.titleFonts.map(function (f) { return [f, f] }) : []; current: parent.titleFont
                        onChosen: function (id) { Backend.set(win.clip.id, "style.font", id) } }
                    TextBox { id: fontFind; objectName: "fontFind"; width: parent.width; height: 30; placeholder: "Find an installed font"
                        onAccepted: if (fontMatches.items.length) fontMatches.chosen(fontMatches.items[0][0]) }
                    Chips { id: fontMatches; visible: fontFind.text.trim().length > 0; current: parent.titleFont
                        items: visible ? parent.fonts.filter(function (f) { return f.toLowerCase().indexOf(fontFind.text.trim().toLowerCase()) >= 0 }).slice(0, 8).map(function (f) { return [f, f] }) : []
                        onChosen: function (id) { Backend.set(win.clip.id, "style.font", id); fontFind.text = ""; fontFind.focusIn() } }
                    Label { objectName: "fontMissing"; visible: parent.fonts.length > 0 && parent.fonts.indexOf(parent.titleFont) < 0; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: "“" + parent.titleFont + "” isn't installed here, so the words are drawn in Inter (or the nearest plain font) instead." }
                    Swatches { key: "colour"; what: "Letters" }
                    Row { spacing: 10; height: 34
                        Toggle { name: "Band behind the words"; anchors.verticalCenter: parent.verticalCenter; on: win.clip.style ? !!win.clip.style.box : false; onToggled: function (v) { Backend.set(win.clip.id, "style.box", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Band behind the words"; font.pixelSize: 12 } }
                    Swatches { visible: !!(win.clip.style && win.clip.style.box); key: "boxColour"; what: "Band"; fallback: "#000000" }
                    Row { spacing: 10; height: 34
                        Toggle { objectName: "outlineToggle"; name: "Outline"; anchors.verticalCenter: parent.verticalCenter; on: !!(win.clip.style && win.clip.style.outline > 0)
                            onToggled: function (v) { Backend.set(win.clip.id, "style.outline", v ? 2 : 0) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Outline"; font.pixelSize: 12 } }
                    Knob { visible: !!(win.clip.style && win.clip.style.outline > 0); label: "Outline thickness"; value: win.clip.style ? win.clip.style.outline || 2 : 2; from: 1; to: 10; zero: 2; decimals: 0; keyboardStep: 1
                        onMoved: function (v) { Backend.set(win.clip.id, "style.outline", Math.round(v)) } }
                    Swatches { visible: !!(win.clip.style && win.clip.style.outline > 0); key: "outlineColour"; what: "Outline"; fallback: "#000000" }
                    Row { spacing: 10; height: 34
                        Toggle { name: "Shadow"; anchors.verticalCenter: parent.verticalCenter; on: win.clip.style ? !!win.clip.style.shadow : false; onToggled: function (v) { Backend.set(win.clip.id, "style.shadow", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Shadow"; font.pixelSize: 12 } } }

                // ---- into the next clip
                Column { visible: win.hasClip && win.clip.kind !== "title" && win.tab === "video";   // (with the clip's place: it sat under every tab)
                        width: parent.width; spacing: 6; topPadding: 8
                    Label { text: "INTO THE NEXT CLIP"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Chips { items: [["", "Cut"]].concat(Backend.transitions.map(function (t) { return [t.id, t.name] })); current: win.clip.transition ? win.clip.transition.kind : ""
                        onChosen: function (id) { var why = Backend.setTransition(win.clip.id, id, win.clip.transition ? win.clip.transition.length : 1.0); if (why) toast.say(why, true) } }
                    Knob { visible: !!win.clip.transition; label: "Transition length"; value: win.clip.transition ? win.clip.transition.length : 1; from: 0.2; to: 4; zero: 1; unit: " s"; decimals: 1
                        onMoved: function (v) { Backend.setTransition(win.clip.id, win.clip.transition.kind, Math.round(v * 10) / 10) } } } } } }

    // ================================================================ the timeline's tools: islands over it
    Row { id: tools; objectName: "timelineTools"; x: 12; y: win.toolsY; height: 40; spacing: 8
        Island { objectName: "toolIsland"; color: win.glass; border.color: win.glassLine
            Seg { text: "Select"; tip: "A"; on: win.tool === "select"; onClicked: win.tool = "select" }
            Seg { text: "Blade"; tip: "B: click a clip to cut it there"; on: win.tool === "blade"; onClicked: win.tool = "blade" }
            Seg { objectName: "slipBtn"; text: "Slip"; tip: "Y (or Alt-drag): slide the footage inside a clip, which stays put"; on: win.tool === "slip"; onClicked: win.tool = "slip" } }
        Island { objectName: "editIsland"; color: win.glass; border.color: win.glassLine
            Seg { text: "Ripple"; tip: "Deleting and trimming close the gaps"; on: win.ripple; onClicked: win.ripple = !win.ripple }
            Seg { text: "Cut Here"; tip: "S: cut at the playhead"; onClicked: { if (!Backend.cut()) toast.say("Nothing under the playhead to cut", true) } }
            Seg { text: "Marker"; tip: "M"; onClicked: Backend.addMarker("") }
            Seg { objectName: "snapBtn"; visible: win.width >= 1240; text: "Snap"; on: Backend.snapping;   // (N does it at any width) tip: Backend.snapping ? "Snapping (N): drags land on clip edges, markers, beats and the playhead, within 8 pixels" : "Snapping is off (N)"
                onClicked: Backend.setSnapping(!Backend.snapping) }
            Seg { objectName: "shotsBtn"; visible: win.hasClip && win.clip.kind === "media" && win.clip.mediaKind === "video"; text: "Find Shots"
                tip: "Cut the picked clip wherever its footage cuts to another shot"; onClicked: Backend.cutAtShots(win.clip.id) }
            Seg { objectName: "editInBtn"; visible: win.hasClip && win.editApp(win.clip.media) !== ""; text: "Edit in " + win.editApp(win.clip.media)
                tip: "Ctrl+Shift+E: open what the picked clip shows or plays there. Each time you save, the film has the new version; the original stays as it is"; onClicked: win.editElsewhere(win.clip.media) }
            Seg { objectName: "pausesBtn"; visible: win.hasClip && win.clip.kind === "media" && !!win.clip.hasAudio; text: "Cut Pauses"
                tip: "Take the pauses out of the picked clip's speech, closing up its track"; onClicked: Backend.removePauses(win.clip.id) } }
        Island { objectName: "trackIsland"; color: win.glass; border.color: win.glassLine
            Seg { text: "+ Video Track"; onClicked: Backend.addTrack("video") }
            Seg { text: "+ Audio Track"; onClicked: Backend.addTrack("audio") } }
        Island { objectName: "panelIsland"; color: win.glass; border.color: win.glassLine
            Seg { objectName: "mixerBtn"; text: "Mixer"; on: win.mixer; onClicked: win.mixer = !win.mixer }
            Seg { objectName: "captionsBtn"; text: Backend.words.busy ? "Listening…" : "Captions"; on: Backend.words.busy; onClicked: win.ask("captions", { files: Backend.captionFiles(), tool: Backend.speechTool() }) } } }
    Island { id: zoomIsland; objectName: "zoomIsland"; x: parent.width - width - 12; y: win.toolsY; color: win.glass; border.color: win.glassLine
        Item { width: 4; height: 1 }
        Glyph { name: "search"; size: 13; anchors.verticalCenter: parent.verticalCenter }
        Meter { objectName: "zoomMeter"; width: Math.max(56, Math.min(160, win.width - (tools.x + tools.width + 12) - 12 - 46)); anchors.verticalCenter: parent.verticalCenter; interactive: true
            name: "Zoom"; valueText: Math.round(win.z / 60 * 100) + " %"
            value: Math.log(win.z / 4) / Math.log(100); onMoved: function (v) { Backend.setZoom(4 * Math.pow(100, v)) } }
        // the whole film in view (and back to the usual zoom): there was no way back once zoomed
        Seg { objectName: "zoomFit"; visible: win.width >= 1240; text: "Fit";   // (Shift+Z at any width) tip: "The whole film in view (" + Math.round(win.z / 60 * 100) + " % now). Double-click: back to 100 %"
            onClicked: Backend.setZoom(Math.max(4, Math.min(400, (lanes.width - 40) / Math.max(5, Backend.length))))
            onDoubleClicked: Backend.setZoom(60) }
        Item { width: 6; height: 1 } }                 // (the length is under the picture, beside the playhead's time)
    // ================================================================ the timeline
    Rectangle { id: tl; objectName: "timeline"; x: 12; y: win.toolsY + 52; width: parent.width - 24; height: parent.height - y - 12; radius: 16; color: win.cutBg; border.width: 1; border.color: win.glassLine; clip: true
        // track names down the left
        Flickable { id: heads; x: 0; y: 38; width: win.headW; height: parent.height - y - 8; contentHeight: lanesCol.height + 20; contentY: lanes.contentY; interactive: false; clip: true
            Column { width: parent.width; spacing: 4
                Repeater { model: Backend.tracks
                    Rectangle { required property var modelData; width: win.headW - 10; x: 8; height: win.rowH(modelData); radius: 10; color: win.glass; border.width: 1; border.color: win.glassLine
                        Label { x: 10; y: 8; text: modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Label { x: 10; y: 26; visible: !blendBtn.visible; text: modelData.role === "captions" ? "captions" : modelData.kind === "video" ? (modelData.id === "v1" ? "main" : "layer") : (modelData.role || "sound"); font.pixelSize: 10; secondary: true }
                        // a layer's way of meeting what's under it: click to go through them
                        Pressable { id: blendBtn; objectName: "blend_" + modelData.id; visible: modelData.kind === "video" && modelData.role !== "captions" && modelData.id !== "v1"
                            x: 6; y: 22; width: blendL.width + 10; height: 18; radius: 5
                            color: (modelData.blend && modelData.blend !== "normal") ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"
                            Accessible.name: "How " + modelData.name + " meets what's under it: " + (win.blendName(modelData) || "Normal")
                            onClicked: { var p = mapToItem(win.contentItem, 0, height); win.blendAt = p; win.blendFor = modelData.id }
                            Label { id: blendL; anchors.centerIn: parent; font.pixelSize: 10; text: (modelData.blend && modelData.blend !== "normal") ? win.blendName(modelData) : "layer"
                                color: (modelData.blend && modelData.blend !== "normal") ? Theme.t.onAccent : Theme.t.text_secondary } }
                        Row { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } spacing: 2
                            Pressable { width: 24; height: 24; radius: 6; onClicked: Backend.setTrack(modelData.id, modelData.kind === "video" ? "hidden" : "muted", !(modelData.hidden || modelData.muted))
                                // (its state said, not only drawn: on or off reached the screen reader as nothing)
                                Accessible.name: (modelData.kind === "video" ? "Hide " : "Mute ") + modelData.name; Accessible.checkable: true; Accessible.checked: !!(modelData.hidden || modelData.muted)
                                Glyph { anchors.centerIn: parent; size: 13; name: modelData.kind === "video" ? "eye" : "volume"; ink: (modelData.hidden || modelData.muted) ? Theme.t.danger : Theme.t.icon; opacity: (modelData.hidden || modelData.muted) ? 0.6 : 1 } }
                            Pressable { width: 24; height: 24; radius: 6; onClicked: Backend.setTrack(modelData.id, "locked", !modelData.locked)
                                Accessible.name: "Lock " + modelData.name; Accessible.checkable: true; Accessible.checked: !!modelData.locked
                                Glyph { anchors.centerIn: parent; size: 13; name: "lock"; ink: modelData.locked ? Theme.t.accent : Theme.t.icon; opacity: modelData.locked ? 1 : 0.35 } } } } } } }

        // inside a compound clip: the way back out, where the track names start
        Pressable { objectName: "breadcrumb"; visible: Backend.inside; x: 8; y: 8; width: win.headW - 10; height: 24; radius: 8; color: hovered ? "#55EC4899" : "#33EC4899"
            border.width: 1; border.color: "#EC4899"; onClicked: Backend.closeCompound()
            readonly property var above: Backend.path.length > 1 ? Backend.path[Backend.path.length - 2] : ({ name: "" })
            Label { x: 8; width: parent.width - 14; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.pixelSize: 11; font.weight: Font.DemiBold
                text: "‹  " + parent.above.name } }
        // the ruler
        Item { id: ruler; x: win.headW; y: 8; width: parent.width - win.headW - 8; height: 26; clip: true
            readonly property real stepS: win.z > 120 ? 1 : win.z > 40 ? 2 : win.z > 15 ? 5 : win.z > 6 ? 10 : 30
            Repeater { model: Math.ceil((ruler.width + lanes.contentX) / (win.z * ruler.stepS)) + 1
                Item { required property int index; readonly property real s: index * ruler.stepS; x: s * win.z - lanes.contentX; width: 1; height: ruler.height
                    Rectangle { width: 1; height: 8; y: ruler.height - 8; color: Theme.t.text_secondary }
                    Label { x: 3; y: 2; text: Math.floor(parent.s / 60) + ":" + ("0" + Math.floor(parent.s % 60)).slice(-2); font.pixelSize: 10; secondary: true } } }
            Rectangle { objectName: "rangeBand"; visible: Backend.markedRange.length === 2; x: (Backend.markedRange[0] || 0) * win.z - lanes.contentX; y: ruler.height - 7
                width: Math.max(2, ((Backend.markedRange[1] || 0) - (Backend.markedRange[0] || 0)) * win.z); height: 7; radius: 2; color: Qt.alpha(Theme.t.accent, 0.55)
                Rectangle { width: 2; height: ruler.height; y: -ruler.height + 7; color: Theme.t.accent }
                Rectangle { anchors.right: parent.right; width: 2; height: ruler.height; y: -ruler.height + 7; color: Theme.t.accent }
                MouseArea { id: rangeArea; anchors.fill: parent; hoverEnabled: true; onDoubleClicked: Backend.markRange("clear") }
                Label { visible: rangeArea.containsMouse; y: -26; anchors.horizontalCenter: parent.horizontalCenter; font.pixelSize: 11; text: "Double-click or Alt+X to clear" } }
            Repeater { model: Backend.markers
                Rectangle { required property var modelData; x: modelData.t * win.z - lanes.contentX - 5; y: 2; width: 10; height: 10; radius: 2; rotation: 45; color: modelData.colour
                    Accessible.role: Accessible.Button; Accessible.name: "Marker " + modelData.name
                    MouseArea { anchors.fill: parent; anchors.margins: -4; onClicked: Backend.seek(modelData.t)
                        // (double-click: its name, which is the chapter's name when the film is exported, its colour, or delete it)
                        onDoubleClicked: { var p = mapToItem(win.contentItem, 0, height); win.markerAt = p; win.marker = modelData; markName.text = modelData.name; markName.focusIn() } } } }
            MouseArea { anchors.fill: parent; z: -1; onPressed: function (m) { Backend.seek((m.x + lanes.contentX) / win.z) } onPositionChanged: function (m) { Backend.seek((m.x + lanes.contentX) / win.z) } } }

        // the lanes
        ScrollRail { flick: lanes }
        Flickable { id: lanes; objectName: "lanes"; x: win.headW; y: 38; width: parent.width - win.headW - 8; height: parent.height - y - 8; clip: true
            contentWidth: Math.max(width, (Backend.length + 30) * win.z); contentHeight: lanesCol.height + 20; boundsBehavior: Flickable.StopAtBounds
            WheelHandler { acceptedModifiers: Qt.ControlModifier; onWheel: function (e) { Backend.setZoom(win.z * (e.angleDelta.y > 0 ? 1.15 : 1 / 1.15)) } }
            // the playhead stays in sight: while playing, the timeline turns the page when it nears the edge; a jump
            // (Home, End, the arrows, a marker) brings it into view (not while the timeline is being dragged)
            Connections { target: Backend
                function onFrameChanged() {
                    if (lanes.moving || lanes.dragging) return
                    var x = Backend.head * win.z, w = lanes.width
                    if (x < lanes.contentX || x > lanes.contentX + w - 24)
                        lanes.contentX = Math.max(0, Math.min(lanes.contentWidth - w, Backend.playing ? x - 40 : x - w / 2))
                } }
            MouseArea { width: lanes.contentWidth; height: Math.max(lanes.height, lanesCol.height); onClicked: function (m) { Backend.pick("", false); Backend.seek(m.x / win.z) } }
            Column { id: lanesCol; width: lanes.contentWidth; spacing: 4
                Repeater { model: Backend.tracks
                    Rectangle { id: lane; required property var modelData; required property int index; width: lanes.contentWidth; height: win.rowH(modelData); radius: 8
                        color: index % 2 ? win.laneB : win.laneA; opacity: modelData.hidden || modelData.muted ? 0.55 : 1
                        Repeater { model: lane.modelData.clips
                            Rectangle { id: cl; required property var modelData
                                property real dx: 0
                                property real dy: 0
                                property real trimL: 0
                                property real trimR: 0
                                property bool slipping: false
                                property real slipX: 0
                                x: (modelData.at * win.z) + dx + trimL; y: 3 + dy; z: dx || dy ? 10 : 1
                                width: Math.max(4, modelData.length * win.z - trimL + trimR); height: lane.height - 6; radius: 7; clip: true
                                color: Qt.rgba(Qt.color(win.clipColour(modelData)).r, Qt.color(win.clipColour(modelData)).g, Qt.color(win.clipColour(modelData)).b, Theme.t.dark ? 0.42 : 0.3)
                                readonly property bool chosen: Backend.picked.indexOf(modelData.id) >= 0
                                border.width: chosen ? 2 : 1; border.color: chosen ? "#FFFFFF" : win.clipColour(modelData)
                                // from the keyboard: Tab reaches each clip (and picks it); Ctrl+Left/Right moves it a frame
                                // (with Shift, a second); Alt+Left/Right moves its end, Alt+Shift+Left/Right its start
                                activeFocusOnTab: true
                                Accessible.role: Accessible.Button
                                Accessible.name: modelData.name + (modelData.missing ? ", missing" : "") + ", on " + lane.modelData.name + ", at " + win.tc(modelData.at) + ", " + (Math.round(modelData.length * 10) / 10) + " seconds"
                                Accessible.description: "Ctrl and the arrows move it; Alt and the arrows trim its end, with Shift its start; Delete removes it"
                                onActiveFocusChanged: if (activeFocus) { win.focusClip = modelData.id; if (!chosen) Backend.pick(modelData.id, false) }
                                Component.onCompleted: if (win.focusClip === modelData.id && (win.activeFocusItem === null || win.activeFocusItem === win.contentItem)) forceActiveFocus()
                                Keys.onPressed: function (e) {
                                    var dir = e.key === Qt.Key_Left ? -1 : e.key === Qt.Key_Right ? 1 : 0
                                    if (!dir) { if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { Backend.pick(modelData.id, false); e.accepted = true } return }
                                    var step = dir * ((e.modifiers & Qt.ShiftModifier) && !(e.modifiers & Qt.AltModifier) ? 1 : 1 / Backend.fps)
                                    if (e.modifiers & Qt.ControlModifier) {
                                        if (!Backend.move(modelData.id, modelData.track, Math.max(0, modelData.at + step))) toast.say("It doesn't fit there", true)
                                    } else if (e.modifiers & Qt.AltModifier) {
                                        if (e.modifiers & Qt.ShiftModifier) Backend.trim(modelData.id, "in", modelData.at + dir / Backend.fps, win.ripple)
                                        else Backend.trim(modelData.id, "out", modelData.end + dir / Backend.fps, win.ripple)
                                    } else return
                                    e.accepted = true }
                                Rectangle { visible: cl.activeFocus; anchors.fill: parent; radius: 7; color: "transparent"; border.width: 2; border.color: Theme.t.accent; z: 20 }
                                // pictures along a video clip
                                Row { visible: cl.modelData.thumbs.length > 0 && lane.modelData.kind === "video"; y: 16; height: parent.height - 18; clip: true; width: parent.width; opacity: 0.85
                                    Repeater { model: Math.min(40, Math.ceil(cl.width / 80))
                                        Image { required property int index; width: 80; height: parent.height; fillMode: Image.PreserveAspectCrop; asynchronous: true
                                            source: cl.modelData.thumbs.length ? cl.modelData.thumbs[Math.min(cl.modelData.thumbs.length - 1, Math.floor(index * 80 / Math.max(1, cl.width) * cl.modelData.thumbs.length))] : "" } } }
                                // the sound's outline
                                Row { visible: cl.modelData.wave.length > 0 && (lane.modelData.kind === "audio" || cl.modelData.thumbs.length === 0); anchors.bottom: parent.bottom; anchors.bottomMargin: 2; height: parent.height - 18; width: parent.width
                                    Repeater { model: cl.modelData.wave
                                        Rectangle { required property real modelData; width: Math.max(1, cl.width / Math.max(1, cl.modelData.wave.length)); height: Math.max(1, modelData * parent.height); anchors.verticalCenter: parent.verticalCenter
                                            color: win.clipColour(cl.modelData); opacity: 0.9 } } }
                                // multicam: where it cuts, and to which angle
                                Repeater { model: cl.modelData.kind === "multicam" ? cl.modelData.cuts : []
                                    Item { required property var modelData; x: modelData[0] * win.z; y: 16; width: 18; height: cl.height - 16
                                        Rectangle { width: 2; height: parent.height; color: "#22D3EE"; visible: parent.x > 0 }
                                        Rectangle { x: 3; y: 3; width: 15; height: 15; radius: 4; color: "#22D3EE"
                                            Text { anchors.centerIn: parent; text: parent.parent.modelData[1] + 1; font.pixelSize: 9; font.weight: Font.Bold; color: "#06202A" } } } }
                                Rectangle { width: parent.width; height: 16; color: Qt.rgba(0, 0, 0, 0.35)
                                    Label { x: 6; width: parent.width - 12; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 10; color: "#FFFFFF"
                                        text: (cl.modelData.missing ? "missing · " : "") + (cl.modelData.kind === "title" ? "T  " : cl.modelData.kind === "compound" ? "⧉  " : cl.modelData.kind === "adjust" ? "◐  " : "") + cl.modelData.name
                                              + (cl.modelData.speed !== 1 && !cl.modelData.bands.length ? "  " + cl.modelData.speed + "×" : "") + (cl.modelData.keys ? "  ◆" + cl.modelData.keys : "")
                                              + (cl.modelData.keyed ? "  · keyed" : "") + (cl.modelData.shaped ? "  · shape" : "") } }
                                // the music's beat, marked on the clip
                                Repeater { model: cl.modelData.beats && cl.modelData.beats.length < 1200 && win.z > 8 ? cl.modelData.beats : []
                                    Rectangle { required property var modelData; x: modelData[0] * win.z; y: modelData[1] ? 16 : cl.height - 12; width: 1; height: modelData[1] ? cl.height - 16 : 10
                                        color: "#FFFFFF"; opacity: modelData[1] ? 0.55 : 0.35 } }
                                // a speed ramp: its stretches, under the clip
                                Repeater { model: cl.modelData.bands
                                    Rectangle { required property var modelData; x: modelData[0] * win.z; y: cl.height - 5; width: Math.max(1, (modelData[1] - modelData[0]) * win.z); height: 5
                                        color: modelData[2] === 0 ? "#EF4444" : modelData[2] < 0.99 ? "#F59E0B" : modelData[2] > 1.01 ? "#3B82F6" : "#9CA3AF" } }
                                // fades
                                Canvas { anchors.fill: parent; visible: cl.modelData.fadeIn > 0 || cl.modelData.fadeOut > 0
                                    onPaint: { var c = getContext("2d"); c.reset(); c.fillStyle = "rgba(0,0,0,0.35)"; var fi = cl.modelData.fadeIn * win.z, fo = cl.modelData.fadeOut * win.z
                                        if (fi > 0) { c.beginPath(); c.moveTo(0, 16); c.lineTo(fi, 16); c.lineTo(0, height); c.closePath(); c.fill() }
                                        if (fo > 0) { c.beginPath(); c.moveTo(width, 16); c.lineTo(width - fo, 16); c.lineTo(width, height); c.closePath(); c.fill() } }
                                    onWidthChanged: requestPaint() }
                                Rectangle { visible: cl.slipping; anchors.centerIn: parent; width: slipL.width + 14; height: 20; radius: 10; color: "#CC000000"; z: 3
                                    Label { id: slipL; anchors.centerIn: parent; font.pixelSize: 10; color: "#FFFFFF"; font.family: Theme.t.fontMono
                                        text: "slip " + (cl.slipX >= 0 ? "+" : "−") + Math.abs(cl.slipX / win.z).toFixed(2) + " s" } }
                                MouseArea { id: body; anchors.fill: parent; anchors.leftMargin: 7; anchors.rightMargin: 7; preventStealing: true
                                    cursorShape: win.tool === "blade" ? Qt.SplitHCursor : win.tool === "slip" ? Qt.SizeHorCursor : Qt.OpenHandCursor
                                    property point from
                                    property bool moved: false
                                    onPressed: function (m) { from = mapToItem(lanes.contentItem, m.x, m.y); moved = false; win.focusClip = ""
                                        cl.slipping = win.tool === "slip" || !!(m.modifiers & Qt.AltModifier); cl.slipX = 0
                                        if (win.tool === "blade") { Backend.pick(cl.modelData.id, false); Backend.seek(cl.modelData.at + (m.x + 7) / win.z); Backend.cut(); return }
                                        if (!cl.chosen || (m.modifiers & Qt.ControlModifier)) Backend.pick(cl.modelData.id, (m.modifiers & Qt.ControlModifier)) }
                                    onPositionChanged: function (m) { if (win.tool === "blade") return; var p = mapToItem(lanes.contentItem, m.x, m.y)
                                        if (cl.slipping) { cl.slipX = from.x - p.x; return }      // drag left: later footage comes into the clip
                                        cl.dx = p.x - from.x; cl.dy = p.y - from.y; moved = Math.abs(cl.dx) + Math.abs(cl.dy) > 3 }
                                    onDoubleClicked: { if (cl.modelData.kind === "compound") Backend.openCompound(cl.modelData.id) }
                                    onReleased: function (m) {
                                        if (win.tool === "blade") return
                                        if (cl.slipping) { cl.slipping = false; if (Math.abs(cl.slipX) > 2) { var why = Backend.slip(cl.modelData.id, cl.slipX / win.z); if (why) toast.say(why, true) } cl.slipX = 0; return }
                                        if (moved) { var t = win.trackAt(lane.y + 3 + cl.dy + height / 2); var ok = Backend.move(cl.modelData.id, t ? t.id : cl.modelData.track, cl.modelData.at + cl.dx / win.z); if (!ok) toast.say("It doesn't fit there", true) }
                                        cl.dx = 0; cl.dy = 0 } }
                                // (wider on a clip with room, at least a third of a short one left to grab in the middle)
                                MouseArea { width: Math.max(4, Math.min(14, parent.width / 3)); height: parent.height; cursorShape: Qt.SizeHorCursor; preventStealing: true
                                    property real fromX
                                    onPressed: function (m) { fromX = mapToItem(lanes.contentItem, m.x, 0).x; Backend.pick(cl.modelData.id, false) }
                                    onPositionChanged: function (m) { cl.trimL = mapToItem(lanes.contentItem, m.x, 0).x - fromX }
                                    onReleased: { if (Math.abs(cl.trimL) > 1 && !Backend.trim(cl.modelData.id, "in", cl.modelData.at + cl.trimL / win.z, win.ripple)) toast.say(win.trimNo, true); cl.trimL = 0 } }
                                MouseArea { anchors.right: parent.right; width: Math.max(4, Math.min(14, parent.width / 3)); height: parent.height; cursorShape: Qt.SizeHorCursor; preventStealing: true
                                    property real fromX
                                    onPressed: function (m) { fromX = mapToItem(lanes.contentItem, m.x, 0).x; Backend.pick(cl.modelData.id, false) }
                                    onPositionChanged: function (m) { cl.trimR = mapToItem(lanes.contentItem, m.x, 0).x - fromX }
                                    onReleased: { if (Math.abs(cl.trimR) > 1 && !Backend.trim(cl.modelData.id, "out", cl.modelData.end + cl.trimR / win.z, win.ripple)) toast.say(win.trimNo, true); cl.trimR = 0 } } }
                        }
                        // transitions sit on the cut, as a bow tie
                        Repeater { model: lane.modelData.clips.filter(function (c) { return !!c.transition })
                            Rectangle { required property var modelData; x: modelData.end * win.z - width / 2; y: (lane.height - height) / 2; width: Math.max(14, modelData.transitionLength * win.z); height: 22; radius: 6; z: 5
                                color: Theme.t.dark ? "#E6FFFFFF" : "#E6111827"
                                Text { anchors.centerIn: parent; text: "⋈"; font.pixelSize: 13; color: Theme.t.dark ? "#111" : "#FFF" }
                                MouseArea { anchors.fill: parent; onClicked: { Backend.pick(modelData.id, false); win.tab = "video" } } } } } } }
            // the playhead
            Rectangle { objectName: "playhead"; x: Backend.head * win.z - 1; y: 0; width: 2; height: Math.max(lanes.height, lanesCol.height); color: Theme.t.danger; z: 20 } }
        // the playhead's head can be dragged to scrub (it was only drawn)
        Rectangle { x: win.headW + Backend.head * win.z - lanes.contentX - 6; y: 26; width: 12; height: 12; radius: 3; rotation: 45; color: Theme.t.danger; visible: x > win.headW - 8 && x < tl.width
            MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.SizeHorCursor; preventStealing: true
                onPositionChanged: function (m) { if (pressed) { var p = mapToItem(lanes, m.x, 0); Backend.seek(Math.max(0, (p.x + lanes.contentX) / win.z)) } } } }
    }
}
