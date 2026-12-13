import QtQuick

// Tempo, "the stage": a glowing transport display sits at the top like the front of a mixing desk, the tracks run
// across the middle as coloured lanes under a ruler of bars, and the bench below changes with what you're working
// on: a piano roll, a drum grid, the drummer's pad, Smart Controls, the mixer or a keyboard. Loops and instruments
// slide in from the right. Warm, like a studio's red "on air" light. The panels are Tempo's own glass (as in Code and
// Clips), the arrangement's tools float as islands over it, and the lanes sit on a deeper pane, as dense as ever.
GlassWindow {
    id: win
    title: "Tempo"; heading: win.editing ? Backend.editor.name + (Backend.editor.dirty ? "  •" : "") : Backend.hasSong ? Backend.song.name : ""; glow: "bottom"; islandColor: glass; islandLineColor: glassLine; width: 1400; height: 880; minimumWidth: 1080; minimumHeight: 680
    property string bench: "auto"                 // auto | roll | drums | drummer | smart | mixer | keys
    readonly property bool editing: Backend.editor.open     // the sound editor is showing (TempoEditor.qml)
    property string edSheet: ""                   // its sheets: export | batch | close
    property string editorCloseTarget: ""
    property string editorBackupPath: ""
    property bool editorCloseWorking: false
    onEdSheetChanged: if (edSheet !== "close") editorCloseTarget = ""
    onClosing: function (event) { event.accepted = win.askEditorClose("window") }
    property bool benchOpen: true
    property string drawer: ""                    // loops | library | ""
    property string loopFamily: "All"
    property real ppb: 26                         // pixels a beat
    property real grid: 0.25                      // the piano roll's grid, in beats
    property int octave: 4
    property bool typing: false                   // musical typing (A W S E D F …)
    property string sheet: Backend.hasSong ? "" : "songs"
    property bool autoOn: false                   // automation lanes
    property var picked: []                       // tracks Ctrl-clicked together, to stack them
    property string selSection: ""
    property var laneMenu: null                   // the knob menu for an automation lane: { tid, x, y }
    property bool duckMenu: false
    // the Tempo lane: shown when the song has changes, unless the button says otherwise (until another song opens)
    property var tempoChoice: ({ song: null, on: false })
    readonly property bool tempoOn: tempoChoice.song === Backend.songId ? tempoChoice.on
                                    : (Backend.song.tempoChanges || []).length > 0 || (Backend.song.sigChanges || []).length > 0
    property int tempoSel: -1                     // the tempo change picked in it
    property string ccKind: "velocity"            // the piano roll's lane: velocity | sustain | bend | mod
    property bool keyRows: false                  // the piano roll shows the song's key on its rows
    function inKey(pitch) { var steps = (Backend.song.mode === "minor") ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11]
        return steps.indexOf(((pitch - (Backend.song.key || 0)) % 12 + 12) % 12) >= 0 }
    property string masterChar: "clean"           // the mastering assistant's choices before it has listened
    property string masterTarget: "streaming"
    readonly property int tracksTop: 62 + (tempoOn ? 54 : 0)
    property string pluginBrowser: ""             // "effect" while the plugin browser is open
    property string pluginCat: "All"
    property var pluginPanel: null                // a plugin's every control and its presets: { tid, index (-1: the instrument), uri, name }
    readonly property var shown: Backend.tracks.filter(function (t) { return !t.hidden })
    readonly property int laneH: rowH + (autoOn ? 30 : 0)
    function rowOf(y) { return win.shown[Math.max(0, Math.min(win.shown.length - 1, Math.floor(y / (win.laneH + 4))))] }
    component Chips: Flow {
        id: chips
        property var items: []        // [[id, name]]
        property string current: ""
        signal chosen(string id)
        width: parent ? parent.width : 280; spacing: 4
        Repeater { model: chips.items
            Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: chips.current === String(modelData[0]); onClicked: chips.chosen(String(modelData[0])) } } }
    component Heading: Label { font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
    // one of a plugin's controls: a switch, a list of named values, or a slider (on a log scale where the plugin asks)
    component PluginKnob: Column {
        id: pk
        property var c: ({})
        property real value: 0
        signal picked(real v)
        spacing: 2
        readonly property bool listed: !!(c.choices && c.choices.length)
        function frac(v) { if (c.log) return Math.log(Math.max(c.min, v) / c.min) / Math.log(c.max / c.min); return (v - c.min) / Math.max(1e-9, c.max - c.min) }
        function unfrac(f) { var v = c.log ? c.min * Math.pow(c.max / c.min, f) : c.min + f * (c.max - c.min); return c.integer ? Math.round(v) : v }
        function shown(v) {
            if (listed) { for (var i = 0; i < c.choices.length; i++) if (Math.abs(c.choices[i][0] - v) < 1e-4) return c.choices[i][1]; return String(Math.round(v)) }
            return c.integer ? String(Math.round(v)) : Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2) }
        function step(d) { var ch = c.choices, k = 0; for (var i = 0; i < ch.length; i++) if (Math.abs(ch[i][0] - value) < 1e-4) k = i; k = Math.max(0, Math.min(ch.length - 1, k + d)); picked(ch[k][0]) }
        Row { visible: !!pk.c.toggle; spacing: 8; height: 24
            Toggle { anchors.verticalCenter: parent.verticalCenter; on: pk.value > 0.5; onToggled: function (v) { pk.picked(v ? 1 : 0) } }
            Label { anchors.verticalCenter: parent.verticalCenter; width: pk.width - 52; elide: Text.ElideRight; text: pk.c.name || ""; font.pixelSize: 11 } }
        Label { visible: !pk.c.toggle; width: pk.width; elide: Text.ElideRight; text: (pk.c.name || "") + (pk.listed ? "" : "  " + pk.shown(pk.value)); font.pixelSize: 10; secondary: true }
        Row { visible: !pk.c.toggle && pk.listed; spacing: 4; height: 24
            Seg { text: "‹"; onClicked: pk.step(-1) }
            Label { anchors.verticalCenter: parent.verticalCenter; width: pk.width - 72; elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter; text: pk.listed ? pk.shown(pk.value) : ""; font.pixelSize: 11 }
            Seg { text: "›"; onClicked: pk.step(1) } }
        Meter { visible: !pk.c.toggle && !pk.listed; width: pk.width; interactive: true; value: Math.max(0, Math.min(1, pk.frac(pk.value))); onMoved: function (v) { pk.picked(pk.unfrac(v)) } } }
    readonly property var song: Backend.song
    readonly property int bpb: song.sig ? song.sig[0] : 4
    readonly property var selTrack: { var t = Backend.tracks; for (var i = 0; i < t.length; i++) if (t[i].id === Backend.selectedTrack) return t[i]; return null }
    readonly property var reg: Backend.selectedRegion !== "" ? Backend.region(Backend.selectedRegion) : ({})
    readonly property string benchKind: bench !== "auto" ? bench : !selTrack ? "keys" : selTrack.kind === "drummer" ? "drummer"
                                        : reg.id && (reg.kind === "audio" || (reg.takeViews || []).length) ? "region"
                                        : selTrack.kind === "audio" || selTrack.kind === "stack" ? "smart" : reg.id && reg.kit ? "drums" : reg.id ? "roll" : "smart"
    readonly property color hot: Theme.t.accent
    readonly property color lcd: "#FF9F5A"
    function trackColour(t) { return t ? t.colour : hot }
    Connections { target: Backend; function onSaid(msg, bad) { toast.say(msg, bad) } }
    // ---- unsaved recording recovery after a crash
    Rectangle { id: recBanner; objectName: "editorRecoveryBanner"; visible: Backend.editor.hasRecovery && !win.editing; z: 55
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 70 }
        width: Math.min(parent.width - 48, recRow.implicitWidth + 28); height: 46; radius: 14; clip: true
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        Row { id: recRow; anchors.centerIn: parent; spacing: 10
            Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; maximumLineCount: 1; elide: Text.ElideRight
                width: Math.min(implicitWidth, Math.max(120, win.width - 260))
                text: "Unsaved edits to “" + (Backend.editor.recovery.name || "Recording") + "” were found after Tempo closed." }
            Btn { objectName: "recoverRecording"; primary: true; text: "Recover"; onClicked: { win.sheet = ""; Backend.editor.recoverUnsaved() } }
            Btn { objectName: "discardRecovery"; text: "Discard"; onClicked: Backend.editor.discardRecovery() } } }
    // ---- a film to score: its picture where the playhead is, above everything
    Rectangle { id: picture; objectName: "pictureWindow"; visible: Backend.hasSong && !!Backend.video.name && win.showPicture && !win.editing; z: 50
        x: parent.width - width - 24; y: 84; width: 300; height: width * Math.max(0.3, Math.min(1.5, (Backend.video.height || 9) / Math.max(1, Backend.video.width || 16))) + 40
        radius: 12; color: "#E0101114"; border.width: 1; border.color: Theme.t.islandLine
        DragHandler { target: picture }
        Image { id: frame; objectName: "pictureFrame"; x: 6; y: 6; width: parent.width - 12; height: parent.height - 40; fillMode: Image.PreserveAspectFit; asynchronous: false; cache: true
            source: Backend.video.ready ? Backend.videoFrame(Backend.seconds) : "" }
        Label { anchors.centerIn: frame; visible: frame.source == ""; color: "#FFFFFF"; font.pixelSize: 11
            text: Backend.video.making ? "Reading the film…" : !Backend.video.there ? "The film isn't where it was" : Backend.video.ready ? "(before or after the film)" : "" }
        Row { x: 8; y: parent.height - 30; spacing: 6; height: 24
            Label { anchors.verticalCenter: parent.verticalCenter; width: 110; color: "#FFFFFF"; font.family: Theme.t.fontMono; font.pixelSize: 11
                readonly property real at: Backend.seconds + (Backend.video.offset || 0)
                text: Math.floor(at / 60) + ":" + ("0" + (Math.floor(at) % 60)).slice(-2) + ":" + ("0" + Math.floor((at % 1) * (Backend.video.fps || 25))).slice(-2) }
            Seg { anchors.verticalCenter: parent.verticalCenter; text: "−¼ s"; tip: "The song starts earlier in the film"; onClicked: Backend.setVideoOffset((Backend.video.offset || 0) - 0.25) }
            Seg { anchors.verticalCenter: parent.verticalCenter; text: "+¼ s"; tip: "The song starts later in the film"; onClicked: Backend.setVideoOffset((Backend.video.offset || 0) + 0.25) }
            Seg { anchors.verticalCenter: parent.verticalCenter; icon: "x"; tip: "Hide (Ctrl+Shift+P shows it)"; onClicked: win.showPicture = false } } }
    property bool showPicture: true
    Shortcut { sequence: "Ctrl+Shift+P"; onActivated: win.showPicture = !win.showPicture }
    // MIDI files and sounds dropped on the window come in as tracks (loops have a drop area of their own)
    DropArea { anchors.fill: parent; enabled: !win.editing && !dragger.dragging; keys: ["text/uri-list"]; onDropped: function (d) { if (d.hasUrls) Backend.importFiles(d.urls) } }

    DragOut { id: dragger; shelf: Backend.dragShelf; onTrouble: function (why, bad) { toast.say(why, bad) } }

    // (the sound editor has keys of its own while it's showing; a sheet, or a name being typed, has the keyboard to itself)
    readonly property bool songKeys: win.sheet === "" && !win.editing && !win.typingText
    Shortcut { sequence: "Escape"; enabled: win.sheet !== "" && !win.editing && (win.sheet !== "songs" || Backend.hasSong); onActivated: win.sheet = "" }
    Shortcut { sequence: "Space"; enabled: win.songKeys; onActivated: Backend.toggle() }
    Shortcut { sequence: "R"; enabled: win.songKeys && !win.typing; onActivated: Backend.recording ? Backend.stop() : Backend.record() }
    Shortcut { sequence: "Return"; enabled: win.songKeys; onActivated: Backend.toStart() }
    Shortcut { sequence: "C"; enabled: win.songKeys && !win.typing; onActivated: Backend.setSong("cycle", Object.assign({}, win.song.cycle, { on: !win.song.cycle.on })) }
    Shortcut { sequence: "A"; enabled: win.songKeys && !win.typing; onActivated: win.autoOn = !win.autoOn }      // automation lanes
    Shortcut { sequence: "K"; enabled: win.songKeys && !win.typing; onActivated: Backend.setSong("metronome", !win.song.metronome) }
    Shortcut { sequences: [StandardKey.Undo]; enabled: win.songKeys; onActivated: Backend.undo() }
    Shortcut { sequences: [StandardKey.Redo, "Ctrl+Shift+Z"]; enabled: win.songKeys; onActivated: Backend.redo() }
    Shortcut { sequences: [StandardKey.Copy]; enabled: win.songKeys; onActivated: Backend.copySound(Backend.selectedRegion) }      // (none chosen: the song)
    Shortcut { sequence: "Ctrl+D"; enabled: win.songKeys; onActivated: if (Backend.selectedRegion) Backend.duplicateRegion(Backend.selectedRegion) }
    Shortcut { sequence: "Delete"; enabled: win.songKeys; onActivated: if (Backend.selectedRegion) Backend.removeRegion(Backend.selectedRegion) }
    Shortcut { sequence: "Ctrl+T"; enabled: win.songKeys; onActivated: if (Backend.selectedRegion) Backend.splitRegion(Backend.selectedRegion, Backend.position) }
    Shortcut { sequence: "Ctrl+K"; enabled: win.sheet === "" && !win.editing && !win.typingText; onActivated: { win.typing = !win.typing; if (win.typing) keyCatcher.forceActiveFocus() } }
    // musical typing: the computer keyboard as a piano while it's on
    Item { id: keyCatcher; focus: win.typing
        Keys.onPressed: function (e) {
            if (e.isAutoRepeat) { e.accepted = true; return }
            if (e.text === "z") { win.octave = Math.max(1, win.octave - 1); e.accepted = true; return }
            if (e.text === "x") { win.octave = Math.min(7, win.octave + 1); e.accepted = true; return }
            var k = Backend.keyPitch(e.text); if (k >= 0) { Backend.noteOn(12 * (win.octave + 1) + k, 100); e.accepted = true } }
        Keys.onReleased: function (e) { if (e.isAutoRepeat) return; var k = Backend.keyPitch(e.text); if (k >= 0) { Backend.noteOff(12 * (win.octave + 1) + k); e.accepted = true } } }

    function openRecording() { Picker.open("Edit a recording", [["Sounds", "*.wav *.flac *.mp3 *.ogg *.oga *.opus *.m4a *.aac *.aif *.aiff *.wma *.WAV *.MP3 *.FLAC *.M4A"]],
                                           function (p) { if (p.length) { win.sheet = ""; Backend.editor.openFile(p[0]) } }) }
    function askEditorClose(target) {
        if (editorCloseWorking || !Backend.editor.prepareClose()) {
            if (!editing) toast.say("Wait for the recording to finish opening before closing.", true)
            return false
        }
        if (!Backend.editor.dirty) return true
        editorCloseTarget = target
        if (edSheet !== "close") editorBackupPath = Backend.editor.planCloseBackup()
        edSheet = "close"
        return false
    }
    function leaveEditor() { if (askEditorClose("editor")) Backend.editor.close() }
    function confirmEditorClose(save) {
        editorCloseWorking = true
        Backend.editor.confirmClose(save)
    }
    Connections { target: Backend.editor
        function onCloseFinished(ok) {
            var target = win.editorCloseTarget
            win.editorCloseWorking = false
            if (!ok) {
                win.editorBackupPath = Backend.editor.planCloseBackup()
                return
            }
            win.edSheet = ""
            if (target === "window") Qt.callLater(function () { win.close() })
            else if (target === "open") win.openRecording()
            else toast.say("Backup saved to " + win.editorBackupPath, false)
        }
    }
    toolbar: [
        Seg { visible: !win.editing; icon: "download"; property string word: "Export"; text: topWords.shown(word); tip: word; enabled: Backend.hasSong; onClicked: win.sheet = "export" },
        DragOut.Handle { objectName: "dragSong"; visible: !win.editing && Backend.hasSong; property string word: "Drag"; icon: "hand"; text: topWords.shown(word); tip: "Drag the song to a folder or another app, as a WAV. A click copies it"
            out: dragger; ask: function (ticket) { Backend.dragOut(ticket, "") } onClicked: Backend.copySound("") },
        Seg { visible: !win.editing; objectName: "sfxButton"; icon: "bolt"; property string word: "Effect"; text: topWords.shown(word); tip: "Make a sound effect"; onClicked: win.sheet = "sfx" },
        Seg { visible: !win.editing; icon: "sliders"; property string word: "Mixer"; text: topWords.shown(word); tip: word; on: win.benchOpen && win.benchKind === "mixer"; onClicked: { win.bench = win.bench === "mixer" ? "auto" : "mixer"; win.benchOpen = true } },
        Seg { visible: !win.editing; icon: "music"; property string word: "Instruments"; text: topWords.shown(word); tip: word; on: win.drawer === "library"; onClicked: win.drawer = win.drawer === "library" ? "" : "library" },
        Seg { visible: !win.editing; icon: "refresh"; property string word: "Loops"; text: topWords.shown(word); tip: word; on: win.drawer === "loops"; onClicked: win.drawer = win.drawer === "loops" ? "" : "loops" },
        Seg { visible: !win.editing; objectName: "editSoundButton"; icon: "wave"; tip: "Edit a recording on its own"; onClicked: win.openRecording() },
        Seg { visible: !win.editing; icon: "list"; tip: "Songs"; onClicked: win.sheet = "songs" },
        // the sound editor's (first is rightmost)
        Seg { visible: win.editing; enabled: win.edSheet !== "close"; objectName: "edClose"; icon: Backend.editor.region ? "back" : "x"; property string word: Backend.editor.region ? "Back to the Song" : ""; text: topWords.shown(word)
              tip: word || "Close the recording"; onClicked: win.leaveEditor() },
        Seg { visible: win.editing; enabled: win.edSheet !== "close"; objectName: "edSave"; icon: Backend.editor.region ? "check" : "save"; property string word: Backend.editor.region ? "Done" : "Save"; text: topWords.shown(word); primary: Backend.editor.dirty
              tip: Backend.editor.region ? "Put the edited sound back into the song" : "Save over the file (Ctrl+S)"; onClicked: Backend.editor.save() },
        Seg { visible: win.editing && !Backend.editor.region; enabled: win.edSheet !== "close"; objectName: "edExport"; icon: "download"; property string word: "Save a Copy"; text: topWords.shown(word); tip: word; onClicked: win.edSheet = "export" },
        Seg { visible: win.editing && !Backend.editor.region; enabled: win.edSheet !== "close"; objectName: "edBatch"; icon: "layers"; tip: "A recipe on many files at once"; onClicked: win.edSheet = "batch" },
        Seg { visible: win.editing && !Backend.editor.region; enabled: win.edSheet !== "close"; icon: "folderopen"; tip: "Open another recording"
              onClicked: if (win.askEditorClose("open")) win.openRecording() }
    ]

    // ================================================================ room in the top row
    // Between the name and the toolbar sits the transport. When they don't all fit, the toolbar's buttons give up their
    // words, the ones beside the transport first. When even that isn't enough, the transport gets a row of its own and
    // everything under it moves down (Slides does the same with its formatting).
    readonly property int topGap: 12
    readonly property real middleWidth: editing ? (editorLoader.item ? editorLoader.item.transportWidth : 0) : Backend.hasSong ? transport.width + topGap : 0
    readonly property real topRoom: width - liftRight - titleEnd - topGap - topWords.barWidth(toolbar)      // what the name and the bare toolbar leave
    readonly property bool ownRow: middleWidth > topRoom
    readonly property int transportY: ownRow ? 60 : 10
    readonly property int rowDown: transportY - 10          // how far that moves what's below
    TempoWords { id: topWords; buttons: win.toolbar; room: win.topRoom - (win.ownRow ? 0 : win.middleWidth) }

    // ================================================================ the transport display
    Rectangle { id: transport; objectName: "transport"; z: 6; visible: Backend.hasSong && !win.editing; x: win.ownRow ? Math.max(12, (parent.width - width) / 2) : Math.max(win.titleEnd + 12, Math.min((parent.width - width) / 2 - 90, win.toolStart - width - 12)); y: win.transportY; height: 50; width: tRow.width + 16; radius: 18
        color: win.topGlass; border.width: 1; border.color: win.topGlassLine
        Row { id: tRow; x: 8; anchors.verticalCenter: parent.verticalCenter; spacing: 3
            Seg { icon: "prev"; tip: "To the start (Return)"; onClicked: Backend.toStart() }
            Pressable { objectName: "playBtn"; name: Backend.playing ? "Stop" : "Play"; width: 40; height: 34; radius: 12; color: Backend.playing ? win.hot : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.toggle()
                Glyph { anchors.centerIn: parent; name: Backend.playing ? "pause" : "play"; size: 16; ink: Backend.playing ? Theme.t.onAccent : Theme.t.icon } }
            Pressable { objectName: "recBtn"; name: Backend.recording ? "Stop Recording" : "Record"; width: 40; height: 34; radius: 12; color: Backend.recording ? Theme.t.danger : (hovered ? Theme.t.hover : "transparent")
                onClicked: Backend.recording ? Backend.stop() : Backend.record()
                Rectangle { anchors.centerIn: parent; width: 14; height: 14; radius: 7; color: Backend.recording ? Theme.t.onDanger : Theme.t.danger } }
            Seg { icon: "refresh"; tip: "Cycle (C)"; on: !!(win.song.cycle && win.song.cycle.on); onClicked: Backend.setSong("cycle", Object.assign({}, win.song.cycle, { on: !win.song.cycle.on })) }
            // the display
            Rectangle { width: 330; height: 38; radius: 10; color: "#0E0A08"; border.width: 1; border.color: "#2A1C14"; anchors.verticalCenter: parent.verticalCenter
                Row { anchors.centerIn: parent; spacing: 16
                    Column { anchors.verticalCenter: parent.verticalCenter
                        Text { objectName: "lcdBar"; text: Backend.clock; color: win.lcd; font.family: Theme.t.fontMono; font.pixelSize: 19; font.weight: Font.DemiBold; anchors.horizontalCenter: parent.horizontalCenter }
                        Text { text: "BAR   BEAT"; color: "#A87454"; font.pixelSize: 9; font.letterSpacing: 1; anchors.horizontalCenter: parent.horizontalCenter } }
                    Column { anchors.verticalCenter: parent.verticalCenter
                        Text { text: Backend.time; color: win.lcd; font.family: Theme.t.fontMono; font.pixelSize: 13; anchors.horizontalCenter: parent.horizontalCenter }
                        Text { text: "TIME"; color: "#A87454"; font.pixelSize: 9; font.letterSpacing: 1; anchors.horizontalCenter: parent.horizontalCenter } }
                    Column { anchors.verticalCenter: parent.verticalCenter
                        Text { objectName: "lcdTempo"; text: Math.round(Backend.tempoNow || 120); color: win.lcd; font.family: Theme.t.fontMono; font.pixelSize: 15; anchors.horizontalCenter: parent.horizontalCenter
                            MouseArea { anchors.fill: parent; anchors.margins: -6; cursorShape: Qt.SizeVerCursor; property real y0: 0; property real t0: 120
                                onPressed: function (m) { y0 = m.y; t0 = Backend.tempoNow } onPositionChanged: function (m) { Backend.setTempoHere(Math.round(t0 + (y0 - m.y) / 3)) }
                                onWheel: function (w) { Backend.setTempoHere(Backend.tempoNow + (w.angleDelta.y > 0 ? 1 : -1)) } } }
                        Text { id: tapLabel; objectName: "tapTempo"; text: tapFlash.running ? "TAP · " + tapLabel.taps : "TEMPO · TAP"; color: tapFlash.running ? win.lcd : "#8A5A3C"
                            font.pixelSize: 9; font.letterSpacing: 1; anchors.horizontalCenter: parent.horizontalCenter
                            property int taps: 0
                            Timer { id: tapFlash; interval: 2200 }
                            Connections { target: Backend; function onTapped(n) { tapLabel.taps = n; tapFlash.restart() } }
                            MouseArea { anchors.fill: parent; anchors.margins: -5; cursorShape: Qt.PointingHandCursor; onPressed: Backend.tapTempo() } } }
                    Column { anchors.verticalCenter: parent.verticalCenter
                        Text { text: (Backend.sigNow || [4, 4]).join("/"); color: win.lcd; font.family: Theme.t.fontMono; font.pixelSize: 13; anchors.horizontalCenter: parent.horizontalCenter
                            MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: { var opts = [[4, 4], [3, 4], [6, 8], [2, 4], [5, 4], [7, 8]], cur = (Backend.sigNow || [4, 4]).join("/"), k = 0
                                for (var i = 0; i < opts.length; i++) if (opts[i].join("/") === cur) k = (i + 1) % opts.length; Backend.setSignatureAt(Backend.position, opts[k][0], opts[k][1]) } } }
                        Text { text: "TIME SIG"; color: "#A87454"; font.pixelSize: 9; font.letterSpacing: 1; anchors.horizontalCenter: parent.horizontalCenter } }
                    Column { anchors.verticalCenter: parent.verticalCenter
                        Text { text: Backend.noteNames[win.song.key || 0].replace(/-?\d+$/, "") + (win.song.mode === "minor" ? " min" : " maj"); color: win.lcd; font.family: Theme.t.fontMono; font.pixelSize: 13; anchors.horizontalCenter: parent.horizontalCenter
                            MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: win.sheet = "key" } }
                        Text { text: "KEY"; color: "#A87454"; font.pixelSize: 9; font.letterSpacing: 1; anchors.horizontalCenter: parent.horizontalCenter } } } }
            Seg { icon: "bell"; tip: "Metronome (K)"; on: !!win.song.metronome; onClicked: Backend.setSong("metronome", !win.song.metronome) }
            Seg { text: "1234"; tip: "Count in a bar before recording"; on: (win.song.countIn || 0) > 0; onClicked: Backend.setSong("countIn", win.song.countIn > 0 ? 0 : 1) }
            Seg { icon: "keyboard"; tip: "Musical typing (Ctrl+K): A–K play notes, Z and X change octave"; on: win.typing; onClicked: { win.typing = !win.typing; if (win.typing) keyCatcher.forceActiveFocus() } } } }

    // ================================================================ the arrangement's tools: islands over it
    // They share one row with what can be done to the selected region or section, so their words go too when it's full.
    // (z: above the arrangement, or it would cover their tips)
    TempoWords { id: arrWords; buttons: addIsland.items.concat(regionIsland.items, secIsland.items)
        readonly property int gaps: 4 * 8                   // between the five islands there can be
        readonly property real bare: [addIsland, undoIsland, zoomIsland, regionIsland, secIsland].reduce(function (sum, island) { return sum + (island.visible ? barWidth(island.items) : 0) }, 0)
        room: arrange.width - gaps - bare }
    Row { id: arrTools; objectName: "arrangeTools"; z: 1; visible: Backend.hasSong && !win.editing; x: arrange.x; y: 70 + win.rowDown; height: 40; spacing: 8
        Island { id: addIsland; objectName: "addIsland"; color: win.glass; border.color: win.glassLine
            Seg { icon: "plus"; property string word: "Instrument"; text: arrWords.shown(word); tip: word; onClicked: Backend.addTrack("instrument", "grand") }
            Seg { property string word: "Drummer"; icon: text ? "" : "disc"; text: arrWords.shown(word); tip: word; onClicked: Backend.addTrack("drummer", "drums") }
            Seg { icon: "mic"; property string word: "Voice or Guitar"; text: arrWords.shown(word); tip: word; onClicked: Backend.addTrack("audio", "") }
            Seg { objectName: "autoBtn"; text: "A"; tip: "Automation: draw any knob over time"; on: win.autoOn; onClicked: win.autoOn = !win.autoOn }
            Seg { objectName: "tempoBtn"; property string word: "Tempo"; icon: text ? "" : "gauge"; text: arrWords.shown(word); tip: "Tempo and time signature: changes along the song"; on: win.tempoOn; onClicked: win.tempoChoice = { song: Backend.songId, on: !win.tempoOn } }
            Seg { objectName: "stackBtn"; visible: win.picked.length >= 2; icon: "layers"; text: "Stack " + win.picked.length; tip: "These tracks play into one stack with its own effects and fader"
                onClicked: { Backend.makeStack(win.picked); win.picked = [] } } }
        Island { id: undoIsland; objectName: "undoIsland"; color: win.glass; border.color: win.glassLine
            Seg { icon: "undo"; enabled: Backend.canUndo; opacity: enabled ? 1 : 0.4; tip: "Undo (Ctrl+Z)"; onClicked: Backend.undo() }
            Seg { icon: "redo"; enabled: Backend.canRedo; opacity: enabled ? 1 : 0.4; tip: "Redo"; onClicked: Backend.redo() } } }
    Row { objectName: "arrangeActions"; z: 1; visible: Backend.hasSong && !win.editing; x: arrange.x + arrange.width - width; y: 70 + win.rowDown; height: 40; spacing: 8; layoutDirection: Qt.RightToLeft
        Island { id: zoomIsland; objectName: "zoomIsland"; color: win.glass; border.color: win.glassLine
            Item { width: 4; height: 1 }
            Glyph { name: "zoom"; size: 13; anchors.verticalCenter: parent.verticalCenter }
            Meter { width: 120; anchors.verticalCenter: parent.verticalCenter; interactive: true; value: (win.ppb - 8) / 92; onMoved: function (v) { win.ppb = 8 + v * 92 } }
            Item { width: 6; height: 1 } }
        // what to do with the selected region
        Island { id: regionIsland; objectName: "regionIsland"; visible: Backend.selectedRegion !== "" && win.selSection === ""; color: win.glass; border.color: win.glassLine
            Seg { property string word: "Split at Playhead"; icon: text ? "" : "cut"; text: arrWords.shown(word); tip: text ? "Ctrl+T" : "Split at Playhead (Ctrl+T)"; onClicked: Backend.splitRegion(Backend.selectedRegion, Backend.position) }
            Seg { property string word: "Duplicate"; icon: text ? "" : "copy"; text: arrWords.shown(word); tip: text ? "Ctrl+D" : "Duplicate (Ctrl+D)"; onClicked: Backend.duplicateRegion(Backend.selectedRegion) }
            Seg { text: "Loop ×" + (win.reg.loops || 1); tip: "Repeat it"; onClicked: Backend.setLoops(Backend.selectedRegion, ((win.reg.loops || 1) % 8) + 1) }
            DragOut.Handle { objectName: "dragRegion"; icon: "wave"; tip: "Drag its sound to a folder or another app, as a WAV. A click copies it (Ctrl+C)"
                out: dragger; ask: function (ticket) { Backend.dragOut(ticket, Backend.selectedRegion) } onClicked: Backend.copySound(Backend.selectedRegion) }
            Seg { icon: "trash"; danger: true; tip: "Delete"; onClicked: Backend.removeRegion(Backend.selectedRegion) } }
        // what to do with the selected section
        Island { id: secIsland; objectName: "sectionActions"; visible: win.selSection !== ""; color: win.glass; border.color: win.glassLine
            readonly property int at: { var s = Backend.sections; for (var i = 0; i < s.length; i++) if (s[i].id === win.selSection) return i; return -1 }
            Seg { icon: "back"; tip: "Earlier in the song"; enabled: secIsland.at > 0; opacity: enabled ? 1 : 0.4; onClicked: Backend.moveSection(win.selSection, secIsland.at - 1) }
            Seg { icon: "forward"; tip: "Later in the song"; enabled: secIsland.at >= 0 && secIsland.at < Backend.sections.length - 1; opacity: enabled ? 1 : 0.4; onClicked: Backend.moveSection(win.selSection, secIsland.at + 1) }
            Seg { objectName: "copySection"; property string word: "Copy After"; icon: text ? "" : "copy"; text: arrWords.shown(word); tip: "Copy After: play it again straight after; the rest moves along"; onClicked: win.selSection = Backend.duplicateSection(win.selSection) }
            Seg { property string word: "Remove Marker"; icon: text ? "" : "x"; text: arrWords.shown(word); tip: "Remove the marker; the music stays"; onClicked: { Backend.removeSection(win.selSection); win.selSection = "" } }
            Seg { icon: "trash"; danger: true; property string word: "Delete with Music"; text: arrWords.shown(word); tip: "The section and its music go; the song closes up"; onClicked: { Backend.deleteSection(win.selSection); win.selSection = "" } } } }
    // ================================================================ tracks and their lanes
    readonly property int headW: 218
    readonly property int rowH: 64
    Rectangle { id: arrange; objectName: "arrange"; visible: Backend.hasSong && !win.editing; x: 12; y: 122 + win.rowDown; width: parent.width - 24 - (win.drawer !== "" ? 312 : 0)
        height: parent.height - y - 12 - (win.benchOpen ? benchBox.height + 12 : 0); radius: 16; color: win.deepGlass; border.width: 1; border.color: win.glassLine; clip: true
        Behavior on width { NumberAnimation { duration: Theme.t.still ? 0 : 160; easing.type: Easing.OutCubic } }
        // the arrangement: Intro, Verse, Chorus… over the bars
        Row { x: 20; y: 8; height: 20; spacing: 6
            Label { anchors.verticalCenter: parent.verticalCenter; text: "SECTIONS"; font.pixelSize: 9; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
            Pressable { objectName: "addSection"; width: 20; height: 18; radius: 5; anchors.verticalCenter: parent.verticalCenter; onClicked: win.selSection = Backend.addSection("", Backend.position, win.bpb * 8)
                Glyph { anchors.centerIn: parent; name: "plus"; size: 11 } } }
        Item { id: secStrip; objectName: "sections"; x: win.headW; y: 8; width: parent.width - win.headW - 8; height: 20; clip: true
            Repeater { model: Backend.sections
                Rectangle { id: sec; required property var modelData; required property int index; objectName: "section" + index
                    readonly property color ink: ["#FF8A5B", "#4FA3FF", "#3DDC84", "#B57BFF", "#F5C542", "#FF5FA2"][index % 6]
                    readonly property bool on: win.selSection === modelData.id
                    property real dw: 0
                    x: modelData.start * win.ppb - lanes.contentX; width: Math.max(10, modelData.length * win.ppb - 2 + dw); height: 18; radius: 6
                    color: Qt.rgba(ink.r, ink.g, ink.b, on ? 0.75 : 0.35); border.width: on ? 1 : 0; border.color: "#FFFFFF"
                    Label { visible: !secEdit.visible; x: 6; width: parent.width - 12; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; text: sec.modelData.name; font.pixelSize: 10; font.weight: Font.DemiBold; color: "#FFFFFF" }
                    TextInput { id: secEdit; visible: false; x: 6; width: parent.width - 12; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 10; color: "#FFFFFF"; selectByMouse: true
                        onAccepted: { Backend.setSection(sec.modelData.id, "name", text); visible = false } onActiveFocusChanged: if (!activeFocus) visible = false }
                    MouseArea { anchors.fill: parent; anchors.rightMargin: 6
                        onClicked: { win.selSection = sec.modelData.id; Backend.selectRegion(""); Backend.seek(sec.modelData.start) }
                        onDoubleClicked: { secEdit.text = sec.modelData.name; secEdit.visible = true; secEdit.forceActiveFocus(); secEdit.selectAll() } }
                    MouseArea { anchors.right: parent.right; width: 8; height: parent.height; cursorShape: Qt.SizeHorCursor; preventStealing: true; property real x0: 0
                        onPressed: function (m) { x0 = mapToItem(secStrip, m.x, 0).x }
                        onPositionChanged: function (m) { sec.dw = mapToItem(secStrip, m.x, 0).x - x0 }
                        onReleased: { var len = Math.max(win.bpb, Math.round((sec.modelData.length * win.ppb + sec.dw) / win.ppb / win.bpb) * win.bpb); sec.dw = 0; Backend.setSection(sec.modelData.id, "length", len) } } } }
            Label { visible: Backend.sections.length === 0; x: 6; anchors.verticalCenter: parent.verticalCenter; text: "Mark the parts of your song (+) to copy, move or delete a whole verse at once."; font.pixelSize: 10; secondary: true } }

        // the ruler: bars, the cycle and the playhead's handle
        Item { id: ruler; objectName: "ruler"; x: win.headW; y: 30; width: parent.width - win.headW - 8; height: 30; clip: true
            Rectangle { visible: !!(win.song.cycle && win.song.cycle.on); y: 2; height: 10; radius: 4; color: "#F5C542"; opacity: 0.85
                x: (win.song.cycle ? win.song.cycle.start : 0) * win.ppb - lanes.contentX; width: ((win.song.cycle ? win.song.cycle.end - win.song.cycle.start : 0)) * win.ppb
                MouseArea { anchors.fill: parent; property real x0: 0; property var c0: null; cursorShape: Qt.SizeHorCursor
                    onPressed: function (m) { x0 = mapToItem(ruler, m.x, 0).x; c0 = win.song.cycle }
                    onPositionChanged: function (m) { var dx = Math.round((mapToItem(ruler, m.x, 0).x - x0) / win.ppb); Backend.setSong("cycle", { on: true, start: Math.max(0, c0.start + dx), end: Math.max(1, c0.end + dx) }) } }
                Rectangle { anchors.right: parent.right; width: 8; height: parent.height; color: "#C9962A"; radius: 3
                    MouseArea { anchors.fill: parent; anchors.margins: -3; cursorShape: Qt.SizeHorCursor
                        onPositionChanged: function (m) { var b = Math.max(win.song.cycle.start + 1, Math.round((mapToItem(ruler, m.x, 0).x + lanes.contentX) / win.ppb)); Backend.setSong("cycle", Object.assign({}, win.song.cycle, { end: b })) } } } }
            Repeater { model: { Backend.song; return Backend.bars(lanes.contentX / win.ppb, (lanes.contentX + ruler.width) / win.ppb + 1) }
                Item { required property var modelData; x: modelData[0] * win.ppb - lanes.contentX; height: ruler.height
                    Rectangle { y: 14; width: 1; height: 16; color: Theme.t.text_secondary; opacity: 0.6 }
                    Label { x: 4; y: 14; text: modelData[1] + (modelData[2] ? "  " + modelData[2] : ""); font.pixelSize: 10; secondary: !modelData[2]; color: modelData[2] ? win.hot : Theme.t.text
                        visible: !!modelData[2] || win.ppb * win.bpb > 26 || (modelData[1] - 1) % 4 === 0 } } }
            MouseArea { anchors.fill: parent; z: -1; onPressed: function (m) { Backend.seek(Math.max(0, (m.x + lanes.contentX) / win.ppb)) }
                onPositionChanged: function (m) { Backend.seek(Math.max(0, (m.x + lanes.contentX) / win.ppb)) } } }

        // the track headers
        // ---- the Tempo lane: the tempo along the song (a jump, or a glide into a change) and where the signature changes
        Item { id: tempoLane; objectName: "tempoLane"; visible: win.tempoOn; x: 0; y: 62; width: parent.width - 8; height: 50
            Rectangle { x: 8; width: win.headW - 14; height: parent.height; radius: 12; color: Theme.t.dark ? "#10FFFFFF" : "#08000000"
                Label { x: 12; y: 8; text: "Tempo"; font.pixelSize: 12; font.weight: Font.DemiBold }
                Label { x: 12; y: 26; width: parent.width - 20; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                    text: (Backend.song.tempoChanges || []).length ? (Backend.song.tempoChanges.length + " change" + (Backend.song.tempoChanges.length > 1 ? "s" : "") + " · double-click to add") : "Double-click the line to change it" } }
            Item { id: tlArea; x: win.headW; width: parent.width - win.headW; height: parent.height; clip: true
                readonly property real lo: { var c = Backend.song.tempoChanges || [], m = win.song.tempo || 120; for (var i = 0; i < c.length; i++) m = Math.min(m, c[i].bpm); return Math.max(20, m - 15) }
                readonly property real hi: { var c = Backend.song.tempoChanges || [], m = win.song.tempo || 120; for (var i = 0; i < c.length; i++) m = Math.max(m, c[i].bpm); return m + 15 }
                function yOf(bpm) { return 6 + (1 - (bpm - lo) / Math.max(1, hi - lo)) * (height - 12) }
                Rectangle { anchors.fill: parent; radius: 10; color: Theme.t.dark ? "#08FFFFFF" : "#05000000" }
                Canvas { id: tcurve; anchors.fill: parent
                    // (the song read first: the line is drawn again whenever the song changes)
                    property var pts: { Backend.song; return Backend.tempoCurve(lanes.contentX / win.ppb, (lanes.contentX + width) / win.ppb + 1, 96) }
                    onPtsChanged: requestPaint(); onWidthChanged: requestPaint()
                    onPaint: { var c = getContext("2d"); c.reset(); if (!pts.length) return; c.lineWidth = 2; c.strokeStyle = win.hot; c.beginPath()
                        for (var i = 0; i < pts.length; i++) { var x = pts[i][0] * win.ppb - lanes.contentX, y = tlArea.yOf(pts[i][1]); if (i === 0) c.moveTo(x, y); else c.lineTo(x, y) }
                        c.stroke() } }
                MouseArea { anchors.fill: parent; onDoubleClicked: function (m) { win.tempoSel = Backend.addTempoChange((m.x + lanes.contentX) / win.ppb) } onClicked: win.tempoSel = -1 }
                // the changes: drag along and up and down; pick one to change it
                Repeater { model: Backend.song.tempoChanges || []
                    Rectangle { id: tc; required property var modelData; required property int index; objectName: "tempoChange" + index
                        property real dragBeat: -1; property real dragBpm: -1       // while dragged: where it is (written when let go)
                        readonly property real beat: dragBeat >= 0 ? dragBeat : modelData.beat
                        readonly property real bpm: dragBpm >= 0 ? dragBpm : modelData.bpm
                        x: beat * win.ppb - lanes.contentX - 6; y: tlArea.yOf(bpm) - 6; width: 12; height: 12; radius: 6
                        // from the keyboard: Up/Down a beat a minute faster or slower, Left/Right a sixteenth along
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Slider
                        Accessible.name: "Tempo change at beat " + (Math.round((tc.modelData.beat + 1) * 100) / 100)
                        Accessible.description: Math.round(tc.modelData.bpm) + " beats a minute"
                        onActiveFocusChanged: if (activeFocus) win.tempoSel = tc.index
                        Keys.onPressed: function (e) {
                            if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) win.tempoSel = Backend.setTempoChange(tc.index, "bpm", tc.modelData.bpm + (e.key === Qt.Key_Up ? 1 : -1))
                            else if (e.key === Qt.Key_Left || e.key === Qt.Key_Right) win.tempoSel = Backend.setTempoChange(tc.index, "beat", Math.max(1, tc.modelData.beat + (e.key === Qt.Key_Right ? 0.25 : -0.25)))
                            else return
                            e.accepted = true }
                        color: win.tempoSel === index ? "#FFFFFF" : win.hot; border.width: 2; border.color: win.hot
                        Label { x: 14; y: -3; text: Math.round(tc.bpm) + (tc.modelData.glide ? " ↗" : ""); font.pixelSize: 10; font.weight: Font.DemiBold }
                        MouseArea { anchors.fill: parent; anchors.margins: -5; cursorShape: Qt.SizeAllCursor; preventStealing: true; property point p0; property real b0; property real t0
                            onPressed: function (m) { win.tempoSel = tc.index; p0 = mapToItem(tlArea, m.x, m.y); b0 = tc.modelData.beat; t0 = tc.modelData.bpm }
                            onPositionChanged: function (m) { var p = mapToItem(tlArea, m.x, m.y)
                                if (Math.abs(p.y - p0.y) > Math.abs(p.x - p0.x)) { tc.dragBpm = Math.max(20, Math.min(400, Math.round(t0 + (p0.y - p.y) / 2))); tc.dragBeat = -1 }
                                else { tc.dragBeat = Math.max(1, Math.round((b0 + (p.x - p0.x) / win.ppb) * 4) / 4); tc.dragBpm = -1 } }
                            onCanceled: { tc.dragBeat = -1; tc.dragBpm = -1 }
                            onReleased: { var b = tc.dragBeat, t = tc.dragBpm, i = tc.index; tc.dragBeat = -1; tc.dragBpm = -1
                                if (t >= 0 && t !== tc.modelData.bpm) win.tempoSel = Backend.setTempoChange(i, "bpm", t)
                                else if (b >= 0 && b !== tc.modelData.beat) win.tempoSel = Backend.setTempoChange(i, "beat", b) } } } }
                // signature changes, at their bars
                Repeater { model: Backend.song.sigChanges || []
                    Rectangle { required property var modelData; x: modelData.beat * win.ppb - lanes.contentX; y: parent.height - 16; width: sigL.width + 10; height: 14; radius: 5
                        color: Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.25)
                        Label { id: sigL; x: 5; anchors.verticalCenter: parent.verticalCenter; text: modelData.sig.join("/"); font.pixelSize: 9; font.weight: Font.Bold }
                        MouseArea { anchors.fill: parent; onDoubleClicked: Backend.removeSignatureAt(parent.modelData.beat) } } } }
            // the picked change: its tempo, a glide into it, or gone
            Rectangle { objectName: "tempoEditor"; visible: win.tempoSel >= 0 && win.tempoSel < (Backend.song.tempoChanges || []).length; z: 3
                readonly property var c: visible ? Backend.song.tempoChanges[win.tempoSel] : ({ beat: 0, bpm: 120 })
                x: Math.min(parent.width - width - 4, win.headW + c.beat * win.ppb - lanes.contentX + 12); y: 2; width: tedRow.width + 16; height: 46; radius: 12
                color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                Row { id: tedRow; x: 8; anchors.verticalCenter: parent.verticalCenter; spacing: 4; height: 30
                    Seg { text: "−"; onClicked: Backend.setTempoChange(win.tempoSel, "bpm", parent.parent.c.bpm - 1) }
                    Label { anchors.verticalCenter: parent.verticalCenter; width: 62; horizontalAlignment: Text.AlignHCenter; text: Math.round(parent.parent.c.bpm) + " BPM"; font.pixelSize: 12; font.weight: Font.DemiBold }
                    Seg { text: "+"; onClicked: Backend.setTempoChange(win.tempoSel, "bpm", parent.parent.c.bpm + 1) }
                    Seg { objectName: "glideBtn"; text: "Glide"; on: !!parent.parent.c.glide; tip: "Slide here from the tempo before, instead of jumping"; onClicked: Backend.setTempoChange(win.tempoSel, "glide", !parent.parent.c.glide) }
                    Seg { icon: "trash"; danger: true; tip: "Remove"; onClicked: { Backend.removeTempoChange(win.tempoSel); win.tempoSel = -1 } } } } }

        Flickable { id: heads; x: 0; y: win.tracksTop; width: win.headW; height: parent.height - y - 8; contentHeight: lanesCol.height; contentY: lanes.contentY; interactive: false; clip: true
            Column { width: parent.width; spacing: 4
                Repeater { model: win.shown
                    Rectangle { id: head; required property var modelData; required property int index; objectName: "head_" + modelData.id
                        readonly property bool member: !!modelData.output
                        readonly property bool stack: modelData.kind === "stack"
                        x: 8 + (member ? 14 : 0); width: win.headW - 14 - (member ? 14 : 0); height: win.laneH; radius: 12
                        readonly property bool on: Backend.selectedTrack === modelData.id
                        readonly property bool pickedOne: win.picked.length > 1 && win.picked.indexOf(modelData.id) >= 0
                        color: on || pickedOne ? Qt.rgba(Qt.color(modelData.colour).r, Qt.color(modelData.colour).g, Qt.color(modelData.colour).b, 0.18) : (Theme.t.dark ? "#10FFFFFF" : "#08000000")
                        border.width: on || pickedOne ? 1 : 0; border.color: modelData.colour
                        MouseArea { anchors.fill: parent
                            onClicked: function (m) {
                                if (m.modifiers & Qt.ControlModifier) {                  // Ctrl-click: pick several (to stack them)
                                    var p = win.picked.slice(), i = p.indexOf(head.modelData.id)
                                    if (p.length === 0 && Backend.selectedTrack) p.push(Backend.selectedTrack)
                                    if (i >= 0) p.splice(i, 1); else if (p.indexOf(head.modelData.id) < 0) p.push(head.modelData.id)
                                    win.picked = p
                                } else { win.picked = [head.modelData.id]; Backend.selectTrack(head.modelData.id) } } }
                        Rectangle { x: 0; width: 5; height: parent.height; radius: 2; color: head.modelData.colour }
                        Rectangle { x: 14; y: 10; width: 34; height: 34; radius: 10; color: Qt.rgba(Qt.color(head.modelData.colour).r, Qt.color(head.modelData.colour).g, Qt.color(head.modelData.colour).b, 0.28)
                            Glyph { anchors.centerIn: parent; size: 17; ink: head.modelData.colour; name: head.stack ? "layers" : head.modelData.kind === "audio" ? "mic" : head.modelData.kind === "drummer" ? "disc" : head.modelData.family === "Drums" ? "disc" : "music" }
                            MouseArea { enabled: head.stack; anchors.fill: parent; onClicked: Backend.setTrack(head.modelData.id, "open", !head.modelData.open) } }
                        Column { x: 56; y: 9; width: parent.width - 56 - (head.stack ? 60 : 86); spacing: 1
                            Label { width: parent.width; elide: Text.ElideRight; text: head.modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                            Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                                text: (head.modelData.frozenState === "on" ? "❄ " : "") + (head.stack ? (head.modelData.open ? "▾ " : "▸ ") + head.modelData.instName : head.modelData.kind === "audio" ? "Recording" : head.modelData.instName) } }
                        Row { anchors { right: parent.right; rightMargin: 8 } y: 10; spacing: 2
                            Pressable { name: "Mute " + head.modelData.name; width: 24; height: 22; radius: 6; color: head.modelData.mute ? Theme.t.danger : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.setTrack(head.modelData.id, "mute", !head.modelData.mute)
                                Text { anchors.centerIn: parent; text: "M"; font.pixelSize: 10; font.weight: Font.Bold; color: head.modelData.mute ? "#FFFFFF" : Theme.t.text } }
                            Pressable { name: "Solo " + head.modelData.name; width: 24; height: 22; radius: 6; color: head.modelData.solo ? "#F5C542" : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.setTrack(head.modelData.id, "solo", !head.modelData.solo)
                                Text { anchors.centerIn: parent; text: "S"; font.pixelSize: 10; font.weight: Font.Bold; color: head.modelData.solo ? "#111111" : Theme.t.text } }
                            Pressable { visible: !head.stack; name: "Arm " + head.modelData.name + " for Recording"; width: 24; height: 22; radius: 6; color: head.modelData.arm ? Theme.t.danger : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.setTrack(head.modelData.id, "arm", !head.modelData.arm)
                                Rectangle { anchors.centerIn: parent; width: 9; height: 9; radius: 4.5; color: head.modelData.arm ? Theme.t.onDanger : Theme.t.danger } } }
                        // the track's level: a small fader with its meter underneath
                        Item { x: 56; y: 46; width: parent.width - 56 - 12; height: 10
                            Rectangle { y: 7; width: parent.width * Math.min(1, (Backend.levels[head.modelData.id] || 0)); height: 3; radius: 1.5; color: Theme.t.success; opacity: 0.85 }
                            Meter { width: parent.width; height: 6; interactive: true; value: (head.modelData.volume + 60) / 66; onMoved: function (v) { Backend.setTrack(head.modelData.id, "volume", Math.round((v * 66 - 60) * 2) / 2) } } }
                        // which knob the automation lane draws
                        Pressable { objectName: "laneKnob"; visible: win.autoOn; x: 10; y: win.rowH + 2; width: parent.width - 20; height: 24; radius: 7; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: { var p = mapToItem(laneMenuBox.parent, 0, height); win.laneMenu = { tid: head.modelData.id, x: p.x, y: p.y } }
                            Label { x: 6; width: parent.width - 24; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                                text: { var l = Backend.automatable(head.modelData.id); for (var i = 0; i < l.length; i++) if (l[i].param === head.modelData.lane) return l[i].name; return "Volume" } }
                            Glyph { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } name: "down"; size: 10 } } } } } }

        // the lanes
        Flickable { id: lanes; objectName: "lanes"; x: win.headW; y: win.tracksTop; width: parent.width - win.headW - 8; height: parent.height - y - 8; clip: true
            contentWidth: Math.max(width, (Math.max(Backend.length, 32) + 16) * win.ppb); contentHeight: lanesCol.height + 30; boundsBehavior: Flickable.StopAtBounds
            WheelHandler { acceptedModifiers: Qt.ControlModifier; onWheel: function (e) { win.ppb = Math.max(8, Math.min(100, win.ppb * (e.angleDelta.y > 0 ? 1.15 : 1 / 1.15))) } }
            MouseArea { width: lanes.contentWidth; height: Math.max(lanes.height, lanesCol.height); onClicked: function (m) { Backend.selectRegion(""); Backend.seek(m.x / win.ppb) } }
            // bar lines: only those in view (as the ruler's), not one for every bar of the song (a long one made thousands)
            Repeater { model: { Backend.song; return Backend.bars(lanes.contentX / win.ppb, (lanes.contentX + lanes.width) / win.ppb + 1) }
                Rectangle { required property var modelData; x: modelData[0] * win.ppb; width: 1; height: Math.max(lanes.height, lanesCol.height); color: Theme.t.text; opacity: 0.06 } }
            Column { id: lanesCol; width: lanes.contentWidth; spacing: 4
                Repeater { model: win.shown
                    Item { id: lane; required property var modelData; required property int index; width: lanes.contentWidth; height: win.laneH
                        // a stack shows where its tracks play
                        Repeater { model: lane.modelData.kind === "stack" ? lane.modelData.summary : []
                            Rectangle { required property var modelData; x: modelData[0] * win.ppb; y: 10; width: Math.max(2, modelData[1] * win.ppb - 1); height: win.rowH - 20; radius: 6
                                color: Qt.rgba(Qt.color(lane.modelData.colour).r, Qt.color(lane.modelData.colour).g, Qt.color(lane.modelData.colour).b, 0.16)
                                border.width: 1; border.color: Qt.rgba(Qt.color(lane.modelData.colour).r, Qt.color(lane.modelData.colour).g, Qt.color(lane.modelData.colour).b, 0.4) } }
                        DropArea { anchors.fill: parent; keys: ["loop"]
                            onDropped: function (d) { Backend.addLoop(d.source.loopId, lane.modelData.id, Math.max(0, d.x / win.ppb)) } }
                        MouseArea { width: parent.width; height: win.rowH; onDoubleClicked: function (m) { if (lane.modelData.kind !== "stack") Backend.addRegion(lane.modelData.id, m.x / win.ppb, win.bpb * 4) }
                            onClicked: function (m) { Backend.selectTrack(lane.modelData.id); Backend.selectRegion(""); win.selSection = ""; Backend.seek(m.x / win.ppb) } }
                        Repeater { model: lane.modelData.regions
                            Item { id: rg; required property var modelData
                                property real dx: 0
                                property real dw: 0
                                readonly property bool on: Backend.selectedRegion === modelData.id
                                readonly property color ink: lane.modelData.colour
                                x: modelData.start * win.ppb + dx; y: 3; z: on ? 3 : 1; width: modelData.length * modelData.loops * win.ppb + dw; height: win.rowH - 6
                                // repeats, drawn faintly after the first
                                Repeater { model: Math.max(0, rg.modelData.loops - 1)
                                    Rectangle { required property int index; x: (index + 1) * rg.modelData.length * win.ppb; width: rg.modelData.length * win.ppb - 1; height: rg.height; radius: 8
                                        color: Qt.rgba(rg.ink.r, rg.ink.g, rg.ink.b, 0.14); border.width: 1; border.color: Qt.rgba(rg.ink.r, rg.ink.g, rg.ink.b, 0.4) } }
                                Rectangle { id: body; width: rg.modelData.length * win.ppb + rg.dw; height: parent.height; radius: 8; clip: true
                                    color: Qt.rgba(rg.ink.r, rg.ink.g, rg.ink.b, rg.modelData.muted ? 0.1 : 0.3); border.width: rg.on ? 2 : 1; border.color: rg.on ? "#FFFFFF" : rg.ink
                                    Rectangle { width: parent.width; height: 15; color: Qt.rgba(rg.ink.r, rg.ink.g, rg.ink.b, 0.55)
                                        Label { x: 6; width: parent.width - 10; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; text: rg.modelData.name; font.pixelSize: 9; color: "#FFFFFF"; font.weight: Font.DemiBold } }
                                    // notes, drawn small
                                    Repeater { model: rg.modelData.kind !== "audio" ? rg.modelData.notes : []
                                        Rectangle { required property var modelData; readonly property real span: Math.max(6, rg.modelData.high - rg.modelData.low)
                                            x: modelData[0] * win.ppb; width: Math.max(2, modelData[1] * win.ppb - 1); height: rg.modelData.kind === "drummer" ? 3 : 2
                                            y: 18 + (body.height - 24) * (1 - (modelData[2] - rg.modelData.low) / span); color: "#FFFFFF"; opacity: 0.85; radius: 1 } }
                                    // fades drawn as slopes, a badge for takes, ↺ when reversed
                                    Canvas { visible: rg.modelData.kind === "audio" && ((rg.modelData.fadeIn || 0) > 0 || (rg.modelData.fadeOut || 0) > 0); anchors.fill: parent; z: 2
                                        property var k: [rg.modelData.fadeIn, rg.modelData.fadeOut, width]; onKChanged: requestPaint()
                                        onPaint: { var c = getContext("2d"); c.reset(); var bps = win.song.tempo / 60, fi = (rg.modelData.fadeIn || 0) * bps * win.ppb, fo = (rg.modelData.fadeOut || 0) * bps * win.ppb
                                            c.strokeStyle = "#FFFFFF"; c.lineWidth = 1.2; c.beginPath(); c.moveTo(0, height); c.lineTo(fi, 15); c.moveTo(width - fo, 15); c.lineTo(width, height); c.stroke() } }
                                    Rectangle { visible: rg.modelData.takes > 0; anchors { right: parent.right; rightMargin: 4 } y: 17; z: 2; width: tkL.width + 8; height: 16; radius: 4; color: "#C0000000"
                                        Text { id: tkL; anchors.centerIn: parent; text: (rg.modelData.comp.length ? "Comp · " : "Take " + (rg.modelData.take + 1) + " / ") + rg.modelData.takes + (rg.modelData.comp.length ? " takes" : ""); font.pixelSize: 10; color: "#FFFFFF" } }
                                    Text { visible: !!rg.modelData.reverse || !!rg.modelData.transpose || !!rg.modelData.follow; x: 6; y: 17; z: 2; font.pixelSize: 9; color: "#FFFFFF"
                                        text: (rg.modelData.reverse ? "↺ " : "") + (rg.modelData.transpose ? (rg.modelData.transpose > 0 ? "+" : "") + rg.modelData.transpose + " st " : "") + (rg.modelData.follow ? "♩=" : "") }
                                    // a recording's wave
                                    Row { visible: rg.modelData.kind === "audio"; y: 16; height: parent.height - 18; width: parent.width
                                        Repeater { model: rg.modelData.peaks || []
                                            Rectangle { required property real modelData; width: Math.max(1, body.width / Math.max(1, (rg.modelData.peaks || []).length)); height: Math.max(1, modelData * parent.height)
                                                anchors.verticalCenter: parent.verticalCenter; color: "#FFFFFF"; opacity: 0.75 } } } }
                                MouseArea { anchors.fill: body; anchors.rightMargin: 8; preventStealing: true; cursorShape: Qt.OpenHandCursor
                                    property real x0: 0; property real y0: 0; property bool moved: false
                                    onPressed: function (m) { var p = mapToItem(lanes.contentItem, m.x, m.y); x0 = p.x; y0 = p.y; moved = false; var id = rg.modelData.id; win.selSection = ""; Backend.selectRegion(id) }
                                    onPositionChanged: function (m) { var p = mapToItem(lanes.contentItem, m.x, m.y); rg.dx = p.x - x0; moved = Math.abs(rg.dx) > 3 || Math.abs(p.y - y0) > 12 }
                                    onReleased: function (m) {
                                        if (moved) { var p = mapToItem(lanes.contentItem, m.x, m.y), tr = win.rowOf(p.y)
                                            var at = Math.round((rg.modelData.start * win.ppb + rg.dx) / win.ppb * (win.ppb > 30 ? 1 : 1 / win.bpb)) / (win.ppb > 30 ? 1 : 1 / win.bpb)
                                            rg.dx = 0; Backend.moveRegion(rg.modelData.id, tr.id, Math.max(0, at)) }
                                        rg.dx = 0 }
                                    onDoubleClicked: { win.bench = "auto"; win.benchOpen = true } }
                                MouseArea { x: body.width - 8; width: 10; height: parent.height; cursorShape: Qt.SizeHorCursor; preventStealing: true
                                    property real x0: 0
                                    onPressed: function (m) { x0 = mapToItem(lanes.contentItem, m.x, 0).x; Backend.selectRegion(rg.modelData.id) }
                                    onPositionChanged: function (m) { rg.dw = mapToItem(lanes.contentItem, m.x, 0).x - x0 }
                                    onReleased: { var len = Math.max(win.ppb > 30 ? 1 : win.bpb, Math.round((rg.modelData.length * win.ppb + rg.dw) / win.ppb / (win.ppb > 30 ? 1 : win.bpb)) * (win.ppb > 30 ? 1 : win.bpb)); rg.dw = 0; Backend.resizeRegion(rg.modelData.id, len) } } } }
                        // automation: any knob as points on a line; click adds, drag moves, double-click removes
                        Item { id: autoLane; objectName: "autoLane"; visible: win.autoOn; y: win.rowH; width: parent.width; height: 28
                            readonly property string param: lane.modelData.lane || "volume"
                            readonly property var info: { var l = Backend.automatable(lane.modelData.id); for (var i = 0; i < l.length; i++) if (l[i].param === autoLane.param) return l[i]; return { low: -60, high: 6, value: lane.modelData.volume } }
                            readonly property var pts: (lane.modelData.automation && lane.modelData.automation[param]) || []
                            property var live: null                  // the points while one is dragged (written when let go)
                            readonly property var shown: live || pts
                            function yOf(v) { return 2 + (1 - (v - info.low) / (info.high - info.low)) * (height - 4) }
                            function vOf(y) { return Math.max(info.low, Math.min(info.high, info.low + (1 - (y - 2) / (height - 4)) * (info.high - info.low))) }
                            Rectangle { anchors.fill: parent; color: Theme.t.dark ? "#0AFFFFFF" : "#06000000"; radius: 6 }
                            Canvas { id: autoLine; anchors.fill: parent; property var p: [autoLane.shown, autoLane.info]; onPChanged: requestPaint()
                                onPaint: { var c = getContext("2d"); c.reset(); c.strokeStyle = lane.modelData.colour; c.lineWidth = 1.5; c.beginPath()
                                    var p = autoLane.shown; if (!p.length) { var y = autoLane.yOf(autoLane.info.value); c.moveTo(0, y); c.lineTo(width, y) }
                                    else { c.moveTo(0, autoLane.yOf(p[0][1])); for (var i = 0; i < p.length; i++) c.lineTo(p[i][0] * win.ppb, autoLane.yOf(p[i][1])); c.lineTo(width, autoLane.yOf(p[p.length - 1][1])) }
                                    c.stroke() } }
                            MouseArea { anchors.fill: parent; onClicked: function (m) { var p = autoLane.pts.slice(); p.push([m.x / win.ppb, autoLane.vOf(m.y)]); Backend.setAutomation(lane.modelData.id, autoLane.param, p) } }
                            Repeater { model: autoLane.pts
                                Rectangle { required property var modelData; required property int index
                                    readonly property var at: autoLane.live && autoLane.live[index] ? autoLane.live[index] : modelData
                                    x: at[0] * win.ppb - 5; y: autoLane.yOf(at[1]) - 5; width: 10; height: 10; radius: 5
                                    color: "#FFFFFF"; border.width: activeFocus ? 3 : 2; border.color: activeFocus ? Theme.t.accent : lane.modelData.colour
                                    // from the keyboard: Up/Down change its value, Left/Right move it a beat, Delete removes it
                                    activeFocusOnTab: true
                                    Accessible.role: Accessible.Slider
                                    Accessible.name: autoLane.param + " point, beat " + (Math.round((at[0] + 1) * 100) / 100)
                                    Accessible.description: "Value " + Math.round(at[1] * 10) / 10
                                    Keys.onPressed: function (e) { var p = autoLane.pts.slice(), q = p[index].slice(), step = (autoLane.info.high - autoLane.info.low) / 40
                                        if (e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) p.splice(index, 1)
                                        else if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) { q[1] = Math.max(autoLane.info.low, Math.min(autoLane.info.high, q[1] + (e.key === Qt.Key_Up ? step : -step))); p[index] = q }
                                        else if (e.key === Qt.Key_Left || e.key === Qt.Key_Right) { q[0] = Math.max(0, q[0] + (e.key === Qt.Key_Right ? 1 : -1)); p[index] = q }
                                        else return
                                        e.accepted = true; Backend.setAutomation(lane.modelData.id, autoLane.param, p) }
                                    MouseArea { anchors.fill: parent; anchors.margins: -4; preventStealing: true
                                        onPositionChanged: function (m) { var q = mapToItem(autoLane, m.x, m.y), p = (autoLane.live || autoLane.pts).slice(); p[index] = [Math.max(0, q.x / win.ppb), autoLane.vOf(q.y)]; autoLane.live = p }
                                        onReleased: if (autoLane.live) { var p = autoLane.live; autoLane.live = null; Backend.setAutomation(lane.modelData.id, autoLane.param, p) }
                                        onCanceled: autoLane.live = null
                                        onDoubleClicked: { var p = autoLane.pts.slice(); p.splice(index, 1); Backend.setAutomation(lane.modelData.id, autoLane.param, p) } } } } } } } }
            // the playhead
            Rectangle { objectName: "playhead"; x: Backend.position * win.ppb - 1; width: 2; height: Math.max(lanes.height, lanesCol.height); color: Backend.recording ? Theme.t.danger : "#FFFFFF"; z: 20; opacity: 0.9 } }
        Rectangle { visible: Backend.hasSong; x: win.headW + Backend.position * win.ppb - lanes.contentX - 6; y: 48; width: 12; height: 12; radius: 3; rotation: 45; color: Backend.recording ? Theme.t.danger : "#FFFFFF" }
        Label { visible: Backend.tracks.length === 0; anchors.centerIn: parent; secondary: true; text: "Add an instrument, a drummer or a microphone above, or drag in a loop." } }

    // ================================================================ the bench
    Rectangle { id: benchBox; objectName: "bench"; visible: Backend.hasSong && win.benchOpen && !win.editing; x: 12; width: arrange.width; height: Math.min(330, win.height * 0.38); y: parent.height - height - 12; radius: 16
        color: win.glass; border.width: 1; border.color: win.glassLine; clip: true
        // the piano roll's tools are in the tabs' row: when it's full, the tabs give up their words, and then the tools
        TempoWords { id: benchWords; buttons: rollTools.children.concat(benchTabs.children)
            room: benchBox.width - 36 - barWidth(benchTabs.children) - barWidth(rollTools.children) }
        Row { id: benchTabs; objectName: "benchTabs"; z: 1; x: 12; y: 8; spacing: 2; height: 30
            Repeater { model: [["roll", "Piano Roll", "music"], ["drums", "Drum Grid", "grid"], ["drummer", "Drummer", "disc"], ["region", "Region", "wave"], ["smart", "Smart Controls", "gauge"], ["mixer", "Mixer", "sliders"], ["keys", "Keyboard", "keyboard"]]
                Seg { required property var modelData; property string word: modelData[1]; icon: text ? "" : modelData[2]; text: benchWords.shown(word); tip: word; on: win.benchKind === modelData[0]; onClicked: win.bench = modelData[0] } }
            IslandGap {}
            Seg { icon: "down"; tip: "Hide"; onClicked: win.benchOpen = false } }
        Label { anchors { left: benchTabs.right; leftMargin: 10; verticalCenter: benchTabs.verticalCenter } secondary: true; font.pixelSize: 11; elide: Text.ElideRight
            width: Math.min(implicitWidth, parent.width - 24 - (rollTools.visible ? rollTools.width + 12 : 0) - x); visible: width > 40      // (what's picked, also named on its track)
            text: win.selTrack ? win.selTrack.name + (win.reg.id ? "  ·  " + (win.reg.name || "Region") : "") : "" }

        // ---- the piano roll
        Item { id: roll; objectName: "pianoRoll"; visible: win.benchKind === "roll"; x: 12; y: 46; width: parent.width - 24; height: parent.height - 56
            readonly property var notes: win.reg.notes || []
            readonly property int topPitch: 96
            readonly property real nh: 11
            readonly property real bpp: win.ppb * 2.2                         // the roll zooms closer than the arrangement
            Label { visible: !win.reg.id || win.reg.trackKind === "audio"; anchors.centerIn: parent; secondary: true; text: "Pick a region on an instrument track (or double-click a lane to make one) to write its notes here." }
            Row { id: rollTools; objectName: "rollTools"; z: 1; visible: !!win.reg.id; anchors.right: parent.right; y: -38; spacing: 3; height: 30
                Repeater { model: [[1, "1/4"], [0.5, "1/8"], [0.25, "1/16"], [1 / 3, "1/8T"]]
                    Seg { required property var modelData; text: modelData[1]; on: Math.abs(win.grid - modelData[0]) < 1e-3; onClicked: win.grid = modelData[0] } }
                IslandGap {}
                Seg { property string word: "Quantize"; icon: text ? "" : "straighten"; text: benchWords.shown(word); tip: "Quantize: move the notes onto the grid"; onClicked: Backend.quantize(win.reg.id, win.grid, 1.0) }
                Seg { objectName: "legatoBtn"; property string word: "Legato"; icon: text ? "" : "link"; text: benchWords.shown(word); tip: "Legato: hold each note until the next one starts"; onClicked: Backend.legato(win.reg.id) }
                Seg { objectName: "keyRowsBtn"; property string word: "Key"; icon: text ? "" : "key"; text: benchWords.shown(word); tip: "Show the song's key on the rows, and put new notes on them"; on: win.keyRows; onClicked: win.keyRows = !win.keyRows }
                Seg { text: "−12"; onClicked: Backend.transpose(win.reg.id, -12) }
                Seg { text: "+12"; onClicked: Backend.transpose(win.reg.id, 12) } }
            Flickable { id: rollView; visible: !!win.reg.id && win.reg.trackKind !== "audio"; anchors { fill: parent; bottomMargin: 78 } clip: true; boundsBehavior: Flickable.StopAtBounds
                contentWidth: 50 + (win.reg.length || 16) * roll.bpp + 40; contentHeight: (roll.topPitch - 24) * roll.nh
                Component.onCompleted: contentY = (roll.topPitch - 76) * roll.nh
                // the keys down the left
                Column { x: rollView.contentX; z: 3
                    Repeater { model: roll.topPitch - 24
                        Rectangle { required property int index; readonly property int pitch: roll.topPitch - 1 - index; readonly property bool black: [1, 3, 6, 8, 10].indexOf(pitch % 12) >= 0
                            width: 48; height: roll.nh; color: black ? "#1C1C22" : "#ECECEF"; border.width: 1; border.color: "#33000000"
                            Text { visible: parent.pitch % 12 === 0; anchors { right: parent.right; rightMargin: 3; verticalCenter: parent.verticalCenter } text: Backend.noteNames[parent.pitch]; font.pixelSize: 9; color: "#444" }
                            MouseArea { anchors.fill: parent; onPressed: Backend.noteOn(parent.pitch, 100); onReleased: Backend.noteOff(parent.pitch) } } } }
                // the grid
                Item { x: 50; width: (win.reg.length || 16) * roll.bpp; height: rollView.contentHeight
                    Repeater { model: roll.topPitch - 24
                        Rectangle { required property int index; readonly property int pitch: roll.topPitch - 1 - index; y: index * roll.nh; width: parent.width; height: roll.nh
                            color: win.keyRows ? (win.inKey(pitch) ? (pitch % 12 === (Backend.song.key || 0) ? Qt.alpha(Theme.t.accent, 0.16) : Qt.alpha(Theme.t.accent, 0.07)) : (Theme.t.dark ? "#26000000" : "#0D000000"))
                                 : [1, 3, 6, 8, 10].indexOf(pitch % 12) >= 0 ? (Theme.t.dark ? "#0DFFFFFF" : "#08000000") : "transparent" } }
                    Repeater { model: Math.ceil((win.reg.length || 16) / win.grid)
                        Rectangle { required property int index; readonly property real b: index * win.grid; x: b * roll.bpp; width: 1; height: parent.height; color: Theme.t.text
                            opacity: Math.abs(b % win.bpb) < 1e-3 ? 0.25 : Math.abs(b % 1) < 1e-3 ? 0.12 : 0.05 } }
                    MouseArea { anchors.fill: parent
                        onClicked: function (m) { var t = Math.floor(m.x / roll.bpp / win.grid) * win.grid, p = roll.topPitch - 1 - Math.floor(m.y / roll.nh)
                            if (win.keyRows && !win.inKey(p)) p = win.inKey(p + 1) ? p + 1 : p - 1          // (onto the key: the nearest row of it)
                            Backend.addNote(win.reg.id, t, p, win.grid, 100) } }
                    Repeater { model: roll.notes
                        Rectangle { id: nt; required property var modelData
                            property real dx: 0; property real dy: 0; property real dw: 0
                            // from the keyboard: Tab to a note; arrows move it (a grid step, or a semitone), Shift+Left/Right
                            // make it shorter or longer, Delete removes it
                            activeFocusOnTab: true
                            Accessible.role: Accessible.Button
                            Accessible.name: (Backend.noteNames[modelData.p] || ("note " + modelData.p)) + ", beat " + (Math.round((modelData.t + 1) * 100) / 100) + ", " + (Math.round(modelData.d * 100) / 100) + " beats"
                            Accessible.description: "Arrows move it; Shift with Left or Right changes its length; Delete removes it"
                            Keys.onPressed: function (e) { var m = nt.modelData
                                if (e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) Backend.removeNote(win.reg.id, m.i)
                                else if ((e.key === Qt.Key_Left || e.key === Qt.Key_Right) && (e.modifiers & Qt.ShiftModifier)) Backend.resizeNote(win.reg.id, m.i, Math.max(win.grid, m.d + (e.key === Qt.Key_Right ? win.grid : -win.grid)))
                                else if (e.key === Qt.Key_Left || e.key === Qt.Key_Right) Backend.moveNote(win.reg.id, m.i, Math.max(0, m.t + (e.key === Qt.Key_Right ? win.grid : -win.grid)), m.p)
                                else if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) Backend.moveNote(win.reg.id, m.i, m.t, Math.max(24, Math.min(roll.topPitch - 1, m.p + (e.key === Qt.Key_Up ? 1 : -1))))
                                else return
                                e.accepted = true }
                            Rectangle { visible: nt.activeFocus; anchors.fill: parent; anchors.margins: -3; radius: 5; color: "transparent"; border.width: 2; border.color: Theme.t.accent; z: 9 }
                            x: modelData.t * roll.bpp + dx; y: (roll.topPitch - 1 - modelData.p) * roll.nh + dy + 1; width: Math.max(4, modelData.d * roll.bpp + dw - 1); height: roll.nh - 2; radius: 3
                            color: Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.45 + 0.55 * modelData.v / 127); border.width: 1; border.color: "#33000000"
                            MouseArea { anchors.fill: parent; anchors.rightMargin: 6; preventStealing: true; cursorShape: Qt.SizeAllCursor
                                property point p0
                                onPressed: function (m) { p0 = mapToItem(rollView.contentItem, m.x, m.y) }
                                onPositionChanged: function (m) { var p = mapToItem(rollView.contentItem, m.x, m.y); nt.dx = p.x - p0.x; nt.dy = Math.round((p.y - p0.y) / roll.nh) * roll.nh }
                                onReleased: { var t = Math.max(0, Math.round((nt.modelData.t + nt.dx / roll.bpp) / win.grid) * win.grid), p = Math.max(24, Math.min(roll.topPitch - 1, nt.modelData.p - Math.round(nt.dy / roll.nh)))
                                    nt.dx = 0; nt.dy = 0; if (t !== nt.modelData.t || p !== nt.modelData.p) Backend.moveNote(win.reg.id, nt.modelData.i, t, p) }
                                onDoubleClicked: Backend.removeNote(win.reg.id, nt.modelData.i) }
                            MouseArea { anchors.right: parent.right; width: 7; height: parent.height; cursorShape: Qt.SizeHorCursor; preventStealing: true
                                property real x0: 0
                                onPressed: function (m) { x0 = mapToItem(rollView.contentItem, m.x, 0).x }
                                onPositionChanged: function (m) { nt.dw = mapToItem(rollView.contentItem, m.x, 0).x - x0 }
                                onReleased: { var d = Math.max(win.grid, Math.round((nt.modelData.d + nt.dw / roll.bpp) / win.grid) * win.grid); nt.dw = 0; Backend.resizeNote(win.reg.id, nt.modelData.i, d) } } } }
                    // where the song is
                    Rectangle { visible: win.reg.id !== undefined; x: (Backend.position - (win.reg.start || 0)) * roll.bpp; width: 2; height: parent.height; color: "#FFFFFF"; opacity: 0.7 } } } }


        // ---- the region: a recording's gain, fades, reverse, transpose and tempo; takes and comps
        Flickable { id: regionPane; objectName: "regionPane"; visible: win.benchKind === "region"; x: 16; y: 46; width: parent.width - 32; height: parent.height - 54; clip: true
            contentWidth: regionRow.width; boundsBehavior: Flickable.StopAtBounds
            Label { visible: !win.reg.id; anchors.centerIn: parent; secondary: true; text: "Pick a region to shape it here." }
            Row { id: regionRow; visible: !!win.reg.id; spacing: 18; height: parent.height
                // the groove: swing and humanising, as it plays (the notes stay where they were written)
                Column { objectName: "groovePane"; visible: !!win.reg.id && win.reg.kind !== "audio"; width: 220; spacing: 6
                    readonly property var g: win.reg.groove || ({})
                    Heading { text: "GROOVE" }
                    Label { text: "Swing  " + Math.round(parent.g.swing || 50) + " %" + ((parent.g.swing || 50) > 64 && (parent.g.swing || 50) < 69 ? "  (triplets)" : (parent.g.swing || 50) <= 50 ? "  (straight)" : ""); font.pixelSize: 11 }
                    Meter { objectName: "swingMeter"; width: 210; interactive: true; value: ((parent.g.swing || 50) - 50) / 25; onMoved: function (v) { Backend.setGroove(win.reg.id, "swing", 50 + v * 25) } }
                    Chips { width: 210; items: [["0.5", "Swing 1/8"], ["0.25", "Swing 1/16"]]; current: String(parent.g.swingGrid || 0.5); onChosen: function (id) { Backend.setGroove(win.reg.id, "swingGrid", parseFloat(id)) } }
                    Label { text: "Humanize  " + Math.round((parent.g.humanize || 0) * 100) + " %"; font.pixelSize: 11; topPadding: 4 }
                    Meter { objectName: "humanMeter"; width: 210; interactive: true; value: parent.g.humanize || 0; onMoved: function (v) { Backend.setGroove(win.reg.id, "humanize", v) } }
                    Label { width: 210; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: "Played this way; the notes stay where you wrote them." } }
                // pitch: the notes sung, put in tune (to the key by an amount, or each where it's dragged)
                Column { objectName: "pitchPane"; visible: win.reg.kind === "audio"; width: 430; spacing: 6
                    readonly property var tune: win.reg.tune || null
                    Row { spacing: 8; height: 22
                        Heading { anchors.verticalCenter: parent.verticalCenter; text: "PITCH" }
                        Label { anchors.verticalCenter: parent.verticalCenter; visible: !!parent.parent.tune; font.pixelSize: 10; secondary: true
                            text: parent.parent.tune ? parent.parent.tune.notes.length + " notes · drag one to a pitch, double-click to let it follow the key" : "" } }
                    Btn { objectName: "findNotes"; visible: !parent.tune; text: win.reg.finding ? "Finding the notes…" : "Find the Notes"; onClicked: if (!win.reg.finding) Backend.analyzePitch(win.reg.id) }
                    Label { visible: !parent.tune; width: 420; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: "Every note in the recording, sung or played, found so it can be put in tune: all of them to the song's key by as much as you like, or each where you want it." }
                    Row { visible: !!parent.tune; spacing: 8; height: 24
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 150; font.pixelSize: 11; text: "Tune to the key  " + Math.round((parent.parent.tune ? parent.parent.tune.amount : 0) * 100) + " %" }
                        Meter { objectName: "tuneMeter"; anchors.verticalCenter: parent.verticalCenter; width: 180; interactive: true; value: parent.parent.tune ? parent.parent.tune.amount : 0
                            onMoved: function (v) { Backend.setTuneAmount(win.reg.id, v) } }
                        Seg { text: "Reset"; onClicked: Backend.resetTune(win.reg.id) }
                        Seg { objectName: "toMidiBtn"; text: "Make MIDI"; tip: "The notes, as they're tuned, on a new instrument track under this one"; onClicked: Backend.notesToMidi(win.reg.id) } }
                    Rectangle { id: pitchView; objectName: "pitchView"; visible: !!parent.tune; width: 420; height: Math.max(70, regionPane.height - 92); radius: 10; clip: true
                        color: Theme.t.dark ? "#0CFFFFFF" : "#06000000"
                        readonly property var notes: parent.tune ? parent.tune.notes : []
                        readonly property var targets: win.reg.tuneTargets || []
                        readonly property real t0: win.reg.offset || 0
                        readonly property real t1: t0 + Math.max(0.5, win.reg.span || 4)
                        readonly property real lo: { var m = 127; for (var i = 0; i < notes.length; i++) m = Math.min(m, notes[i].p, targets[i] || 127); return Math.floor(m) - 2 }
                        readonly property real hi: { var m = 0; for (var i = 0; i < notes.length; i++) m = Math.max(m, notes[i].p, targets[i] || 0); return Math.ceil(m) + 2 }
                        function xOf(sec) { return (sec - t0) / (t1 - t0) * width }
                        function yOf(p) { return (1 - (p - lo) / Math.max(1, hi - lo)) * (height - 10) + 5 }
                        // a line for each semitone, the key's notes a little stronger
                        Repeater { model: Math.max(0, pitchView.hi - pitchView.lo + 1)
                            Rectangle { required property int index; readonly property int pitch: pitchView.lo + index; y: pitchView.yOf(pitch); width: pitchView.width; height: 1; color: Theme.t.text
                                opacity: pitch % 12 === (win.song.key || 0) ? 0.18 : 0.06
                                Text { visible: parent.pitch % 12 === (win.song.key || 0); x: 4; y: -11; text: Backend.noteNames[parent.pitch]; font.pixelSize: 9; color: Theme.t.text_secondary } } }
                        // as sung: the line of each note, faint
                        Canvas { id: sungLine; anchors.fill: parent; property var n: pitchView.notes; onNChanged: requestPaint()
                            onPaint: { var c = getContext("2d"); c.reset(); c.lineWidth = 1.5; c.strokeStyle = Theme.t.dark ? "rgba(255,255,255,0.35)" : "rgba(0,0,0,0.35)"
                                for (var i = 0; i < n.length; i++) { var cv = n[i].curve; c.beginPath()
                                    for (var k = 0; k < cv.length; k++) { var x = pitchView.xOf(cv[k][0]), y = pitchView.yOf(cv[k][1]); if (k === 0) c.moveTo(x, y); else c.lineTo(x, y) }
                                    c.stroke() } } }
                        // where each goes: a blob to drag
                        Repeater { model: pitchView.notes
                            Rectangle { id: blob; required property var modelData; required property int index
                                readonly property real target: pitchView.targets[index] !== undefined ? pitchView.targets[index] : modelData.p
                                property real dy: 0
                                x: pitchView.xOf(modelData.s); width: Math.max(4, pitchView.xOf(modelData.e) - x); height: 9; radius: 4.5
                                y: pitchView.yOf(target) - height / 2 + dy
                                color: modelData.to !== undefined ? win.hot : Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.55); border.width: 1; border.color: win.hot
                                MouseArea { anchors.fill: parent; anchors.margins: -4; cursorShape: Qt.SizeVerCursor; preventStealing: true; property real y0: 0
                                    onPressed: function (m) { y0 = mapToItem(pitchView, m.x, m.y).y }
                                    onPositionChanged: function (m) { blob.dy = mapToItem(pitchView, m.x, m.y).y - y0 }
                                    onReleased: { var step = (pitchView.height - 10) / Math.max(1, pitchView.hi - pitchView.lo), to = Math.round(blob.target - blob.dy / step); blob.dy = 0
                                        Backend.moveTuneNote(win.reg.id, blob.index, to) }
                                    onDoubleClicked: Backend.moveTuneNote(win.reg.id, blob.index, -1) } } } } }
                // what's in it: drum hits as notes, the chords (of a recording, or of written notes)
                Column { objectName: "insidePane"; visible: !!win.reg.id && !win.reg.kit; width: 230; spacing: 6
                    readonly property var chords: (win.reg.chords || []).filter(function (c) { return c[1] !== "" })
                    Heading { text: win.reg.kind === "audio" ? "FROM THE RECORDING" : "CHORDS" }
                    Btn { objectName: "drumNotesBtn"; visible: win.reg.kind === "audio"; text: win.reg.drumming ? "Listening…" : "Drums to Notes"
                        onClicked: if (!win.reg.drumming) Backend.drumNotes(win.reg.id) }
                    Btn { objectName: "findChordsBtn"; text: win.reg.chording ? "Listening…" : parent.chords.length ? "Find Them Again" : "Find the Chords"
                        onClicked: if (!win.reg.chording) Backend.findChords(win.reg.id) }
                    Flow { objectName: "chordFlow"; visible: parent.chords.length > 0; width: 226; spacing: 4
                        Repeater { model: parent.parent.chords
                            Rectangle { required property var modelData; width: chordName.implicitWidth + 14; height: 24; radius: 7; color: Qt.alpha(win.hot, 0.18); border.width: 1; border.color: Qt.alpha(win.hot, 0.5)
                                Text { id: chordName; anchors.centerIn: parent; text: modelData[1]; color: Theme.t.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                                MouseArea { anchors.fill: parent; onClicked: Backend.seek((win.reg.start || 0) + modelData[0]) } } } }
                    Btn { objectName: "chordsToTrackBtn"; visible: parent.chords.length > 0; text: "Play the Chords"; onClicked: Backend.chordsToTrack(win.reg.id) }
                    Label { width: 226; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: win.reg.kind === "audio" ? "Drums to Notes hears the kick, snare and hi-hat (check them: a hat under a snare can hide). The chords are major and minor, beat by beat."
                                                       : "The chords the notes make, beat by beat (major and minor). Click one to go to it." } }
                Column { visible: win.reg.kind === "audio"; width: 230; spacing: 6
                    Heading { text: "THE RECORDING" }
                    Label { text: "Gain  " + ((win.reg.gain || 0) > 0 ? "+" : "") + (win.reg.gain || 0).toFixed(1) + " dB"; font.pixelSize: 11 }
                    Meter { objectName: "gainMeter"; width: 220; interactive: true; value: ((win.reg.gain || 0) + 30) / 42; onMoved: function (v) { Backend.setRegion(win.reg.id, "gain", Math.round((v * 42 - 30) * 2) / 2) } }
                    Label { text: "Fade in  " + (win.reg.fadeIn || 0).toFixed(2) + " s     Fade out  " + (win.reg.fadeOut || 0).toFixed(2) + " s"; font.pixelSize: 11 }
                    Row { spacing: 10
                        Meter { width: 105; interactive: true; value: Math.min(1, (win.reg.fadeIn || 0) / Math.max(0.01, Math.min(4, win.reg.span || 1))); onMoved: function (v) { Backend.setRegion(win.reg.id, "fadeIn", v * Math.min(4, win.reg.span || 1)) } }
                        Meter { width: 105; interactive: true; value: Math.min(1, (win.reg.fadeOut || 0) / Math.max(0.01, Math.min(4, win.reg.span || 1))); onMoved: function (v) { Backend.setRegion(win.reg.id, "fadeOut", v * Math.min(4, win.reg.span || 1)) } } }
                    Row { spacing: 8; height: 30
                        Toggle { objectName: "reverseToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!win.reg.reverse; onToggled: function (v) { Backend.setRegion(win.reg.id, "reverse", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Reverse"; font.pixelSize: 12 } }
                    Flow { width: 226; spacing: 4
                        Seg { objectName: "editSoundRegion"; anchors.verticalCenter: undefined; icon: "wave"; text: "Edit the Sound…"; tip: "Clean it up, cut it, fix it, in the sound editor"; onClicked: Backend.editRegion(win.reg.id) }
                        Seg { objectName: "normalizeButton"; anchors.verticalCenter: undefined; text: "Normalize"; tip: "Its highest point to 1 dB under full"; onClicked: Backend.normalizeRegion(win.reg.id) }
                        Seg { objectName: "stripButton"; anchors.verticalCenter: undefined; text: "Strip Silence"; tip: "A region for each stretch of sound"; onClicked: Backend.stripSilence(win.reg.id, -45, 0.3) }
                        Seg { objectName: "variationsButton"; anchors.verticalCenter: undefined; text: "5 Variations"; tip: "Five slightly different copies after it"; onClicked: Backend.makeVariations(win.reg.id, 5, 1.5, 1.5) } } }
                Column { visible: win.reg.kind === "audio"; width: 230; spacing: 6
                    Heading { text: "PITCH AND TIME" }
                    Row { spacing: 4; height: 30
                        Seg { text: "−12"; onClicked: Backend.setRegion(win.reg.id, "transpose", (win.reg.transpose || 0) - 12) }
                        Seg { objectName: "transposeDown"; text: "−1"; onClicked: Backend.setRegion(win.reg.id, "transpose", (win.reg.transpose || 0) - 1) }
                        Label { objectName: "transposeValue"; width: 56; horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter; font.family: Theme.t.fontMono
                            text: ((win.reg.transpose || 0) > 0 ? "+" : "") + (win.reg.transpose || 0) + " st" }
                        Seg { objectName: "transposeUp"; text: "+1"; onClicked: Backend.setRegion(win.reg.id, "transpose", (win.reg.transpose || 0) + 1) }
                        Seg { text: "+12"; onClicked: Backend.setRegion(win.reg.id, "transpose", (win.reg.transpose || 0) + 12) } }
                    Row { spacing: 8; height: 30
                        Toggle { objectName: "followToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!win.reg.follow; onToggled: function (v) { Backend.setRegion(win.reg.id, "follow", v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Follow the song's tempo"; font.pixelSize: 12 } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 10
                        text: "Transposing keeps the timing; following the tempo keeps the pitch. Recorded at " + Math.round(win.reg.srcTempo || win.song.tempo) + " BPM." } }
                // takes: one row each; click to play that take, drag across one to use that part (a comp)
                Column { objectName: "takesPanel"; visible: (win.reg.takeViews || []).length > 0; width: Math.max(420, regionPane.width - (win.reg.kind === "audio" ? 520 : 20)); spacing: 4
                    Row { spacing: 8; height: 24
                        Heading { anchors.verticalCenter: parent.verticalCenter; text: "TAKES" }
                        Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 10; text: "Click a take to hear it; drag across the best part of each to comp them." }
                        Seg { objectName: "flattenTakes"; text: "Keep This and Flatten"; onClicked: Backend.flattenTakes(win.reg.id) } }
                    Repeater { model: win.reg.takeViews || []
                        Rectangle { id: tkRow; required property var modelData; required property int index; objectName: "take" + index; width: parent.width; height: 34; radius: 8
                            readonly property bool live: !(win.reg.comp || []).length && win.reg.take === index
                            color: live ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.22) : (Theme.t.dark ? "#0CFFFFFF" : "#06000000"); border.width: live ? 1 : 0; border.color: win.hot
                            Label { x: 8; width: 54; anchors.verticalCenter: parent.verticalCenter; text: tkRow.modelData.name; font.pixelSize: 10; font.weight: Font.DemiBold }
                            Item { id: tkStrip; objectName: "takeStrip"; x: 66; width: parent.width - 74; height: parent.height
                                readonly property real bw: width / Math.max(1, win.reg.length || 4)
                                // the parts of this take the comp uses
                                Repeater { model: (win.reg.comp || []).filter(function (c) { return c[2] === tkRow.index })
                                    Rectangle { required property var modelData; x: modelData[0] * tkStrip.bw; width: (modelData[1] - modelData[0]) * tkStrip.bw; height: parent.height; color: Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.4); radius: 4 } }
                                Row { visible: win.reg.kind === "audio"; anchors.verticalCenter: parent.verticalCenter; height: parent.height - 8; width: parent.width
                                    Repeater { model: tkRow.modelData.peaks || []
                                        Rectangle { required property real modelData; width: Math.max(1, tkStrip.width / Math.max(1, (tkRow.modelData.peaks || []).length)); height: Math.max(1, modelData * parent.height)
                                            anchors.verticalCenter: parent.verticalCenter; color: Theme.t.text; opacity: 0.6 } } }
                                Repeater { model: win.reg.kind !== "audio" ? (tkRow.modelData.notes || []) : []
                                    Rectangle { required property var modelData; readonly property real span: Math.max(6, tkRow.modelData.high - tkRow.modelData.low)
                                        x: modelData[0] * tkStrip.bw; width: Math.max(2, modelData[1] * tkStrip.bw - 1); height: 2; y: 4 + (tkStrip.height - 10) * (1 - (modelData[2] - tkRow.modelData.low) / span); color: Theme.t.text; opacity: 0.7 } }
                                Rectangle { id: swipe; visible: false; height: parent.height; color: "#55FFFFFF"; radius: 4 }
                                MouseArea { anchors.fill: parent; preventStealing: true; property real x0: 0; property bool dragged: false
                                    onPressed: function (m) { x0 = m.x; dragged = false; swipe.x = m.x; swipe.width = 0 }
                                    onPositionChanged: function (m) { dragged = Math.abs(m.x - x0) > 4; swipe.visible = dragged; swipe.x = Math.min(x0, m.x); swipe.width = Math.abs(m.x - x0) }
                                    onReleased: function (m) { swipe.visible = false
                                        if (dragged) Backend.compTake(win.reg.id, Math.min(x0, m.x) / tkStrip.bw, Math.max(x0, m.x) / tkStrip.bw, tkRow.index)
                                        else Backend.chooseTake(win.reg.id, tkRow.index) } } } } } }
                Column { visible: win.reg.kind !== "audio" && !(win.reg.takeViews || []).length; width: 320; spacing: 6
                    Heading { text: "TAKES" }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Turn the cycle on (C) and record: every time round becomes a take. Pick the best one, or comp the best parts of each." } } } }

        // the piano roll's lane: each note's strength, or a controller drawn over the region
        Item { id: ccLane; objectName: "ccLane"; visible: win.benchKind === "roll" && !!win.reg.id && win.reg.trackKind !== "audio"; x: 12; width: parent.width - 24; height: 72
            y: parent.height - 10 - height
            readonly property var pts: ((win.reg.cc || {})[win.ccKind]) || []
            function vy(v) { return win.ccKind === "bend" ? (1 - (v + 1) / 2) * (height - 4) + 2 : (1 - v) * (height - 4) + 2 }
            function vOf(y) { var f = 1 - Math.max(0, Math.min(1, (y - 2) / (height - 4))); return win.ccKind === "bend" ? f * 2 - 1 : f }
            Column { x: 0; width: 48; spacing: 2
                Repeater { model: [["velocity", "Velocity"], ["sustain", "Sustain"], ["bend", "Bend"], ["mod", "Mod"]]
                    Pressable { required property var modelData; width: 48; height: 16; radius: 5; color: win.ccKind === modelData[0] ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.3) : hovered ? Theme.t.hover : "transparent"
                        onClicked: win.ccKind = modelData[0]
                        Label { anchors.centerIn: parent; text: modelData[1]; font.pixelSize: 9 } } } }
            Rectangle { id: ccArea; x: 50; width: parent.width - 50; height: parent.height; radius: 8; clip: true; color: Theme.t.dark ? "#0AFFFFFF" : "#06000000"
                readonly property real ox: -rollView.contentX                      // follows the roll as it scrolls
                Rectangle { visible: win.ccKind === "bend"; y: parent.height / 2; width: parent.width; height: 1; color: Theme.t.text; opacity: 0.15 }
                // velocity: a bar for each note; drag one up or down
                Repeater { model: win.ccKind === "velocity" ? (win.reg.notes || []) : []
                    Rectangle { id: velBar; required property var modelData; x: ccArea.ox + modelData.t * roll.bpp; width: 4; radius: 2; color: win.hot
                        property int dragV: -1                                        // while dragged (written when let go)
                        height: ((dragV >= 0 ? dragV : modelData.v) / 127) * (ccArea.height - 6); y: ccArea.height - height - 2
                        MouseArea { anchors.fill: parent; anchors.margins: -4; anchors.topMargin: -(ccArea.height - parent.height); preventStealing: true; cursorShape: Qt.SizeVerCursor
                            onPositionChanged: function (m) { var p = mapToItem(ccArea, m.x, m.y); velBar.dragV = Math.max(1, Math.min(127, Math.round((1 - p.y / ccArea.height) * 127))) }
                            onCanceled: velBar.dragV = -1
                            onReleased: { var v = velBar.dragV; velBar.dragV = -1; if (v >= 0 && v !== velBar.modelData.v) Backend.setVelocity(win.reg.id, velBar.modelData.i, v) } } } }
                // a controller: the line, its points; click or drag to draw
                Canvas { id: ccCurve; anchors.fill: parent; visible: win.ccKind !== "velocity"
                    property var p: ccLane.pts
                    onPChanged: requestPaint()
                    Connections { target: rollView; function onContentXChanged() { ccCurve.requestPaint() } }
                    onPaint: { var c = getContext("2d"); c.reset(); if (!p.length) return; c.lineWidth = 2; c.strokeStyle = win.hot; c.beginPath()
                        var step = win.ccKind === "sustain"
                        for (var i = 0; i < p.length; i++) { var x = ccArea.ox + p[i][0] * roll.bpp, y = ccLane.vy(p[i][1])
                            if (i === 0) { c.moveTo(0, y); c.lineTo(x, y) } else if (step) { c.lineTo(x, ccLane.vy(p[i - 1][1])); c.lineTo(x, y) } else c.lineTo(x, y) }
                        c.lineTo(width, ccLane.vy(p[p.length - 1][1])); c.stroke()
                        c.fillStyle = win.hot; for (var j = 0; j < p.length; j++) { c.beginPath(); c.arc(ccArea.ox + p[j][0] * roll.bpp, ccLane.vy(p[j][1]), 3.5, 0, Math.PI * 2); c.fill() } } }
                MouseArea { anchors.fill: parent; visible: win.ccKind !== "velocity"; preventStealing: true
                    function draw(m) { var t = Math.round((m.x - ccArea.ox) / roll.bpp / (win.grid / 2)) * (win.grid / 2); Backend.drawControl(win.reg.id, win.ccKind, t, ccLane.vOf(m.y)) }
                    onPressed: function (m) { draw(m) } onPositionChanged: function (m) { draw(m) } }
                Label { visible: win.ccKind !== "velocity" && ccLane.pts.length === 0; anchors.centerIn: parent; font.pixelSize: 10; secondary: true
                    text: win.ccKind === "sustain" ? "Click high to hold the pedal down, low to let it up" : win.ccKind === "bend" ? "Draw the bend: the middle is in tune, the top two semitones up" : "Draw the mod wheel: vibrato" }
                Seg { visible: win.ccKind !== "velocity" && ccLane.pts.length > 0; anchors { right: parent.right; top: parent.top; margins: 4 } text: "Clear"; onClicked: Backend.clearControl(win.reg.id, win.ccKind) } } }

        // ---- the drum grid
        Item { id: drumGrid; objectName: "drumGrid"; visible: win.benchKind === "drums"; x: 12; y: 46; width: parent.width - 24; height: parent.height - 56
            readonly property int steps: Math.round((win.reg.length || 4) * 4)
            readonly property real cw: Math.max(14, Math.min(34, (width - 120) / Math.max(1, steps)))
            Label { visible: !win.reg.id; anchors.centerIn: parent; secondary: true; text: "Pick a region on a drum track to program its beat. Drop a sound on a drum's name to play your own." }
            Flickable { visible: !!win.reg.id; anchors.fill: parent; contentWidth: 120 + drumGrid.steps * drumGrid.cw; contentHeight: Backend.kitRows.length * 20; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column {
                    Repeater { model: Backend.kitRows
                        Row { id: dRow; required property int modelData; height: 20
                            readonly property string own: (win.selTrack && win.selTrack.instrument && win.selTrack.instrument.pads && win.selTrack.instrument.pads[String(modelData)]) || ""
                            Pressable { width: 112; height: 18; radius: 5; color: padDrop.containsDrag ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.35) : hovered ? Theme.t.hover : "transparent"
                                onClicked: { Backend.noteOn(dRow.modelData, 110); Backend.noteOff(dRow.modelData) }
                                Label { x: 6; width: 86; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; font.pixelSize: 10; color: dRow.own ? win.hot : Theme.t.text
                                    text: (Backend.drumNames[String(dRow.modelData)] || dRow.modelData) + (dRow.own ? " ●" : "") }
                                Pressable { visible: dRow.own !== ""; anchors { right: parent.right; rightMargin: 2; verticalCenter: parent.verticalCenter } width: 16; height: 16; radius: 4
                                    onClicked: Backend.clearPad(win.selTrack.id, dRow.modelData); Glyph { anchors.centerIn: parent; name: "x"; size: 8 } }
                                // drop a sound of your own on a drum
                                DropArea { id: padDrop; anchors.fill: parent; keys: ["text/uri-list"]
                                    onDropped: function (d) { if (d.hasUrls && win.selTrack) { Backend.setPad(win.selTrack.id, dRow.modelData, d.urls[0]); d.accept() } } } }
                            Item { width: 8; height: 1 }
                            Repeater { model: drumGrid.steps
                                Rectangle { id: step; required property int index; readonly property bool hit: (win.reg.notes || []).some(function (n) { return n.p === dRow.modelData && Math.abs(n.t - index / 4) < 0.125 - 1e-6 })   // (on its sixteenth, or within half a step of it)
                                    width: drumGrid.cw - 2; height: 17; radius: 4
                                    activeFocusOnTab: true                              // Tab along a row; Space or Enter toggles the step
                                    Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: hit
                                    Accessible.name: (Backend.drumNames[String(dRow.modelData)] || ("drum " + dRow.modelData)) + ", step " + (index + 1)
                                    Keys.onPressed: function (e) { if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { Backend.toggleStep(win.reg.id, dRow.modelData, step.index); e.accepted = true } }
                                    Rectangle { visible: step.activeFocus; anchors.fill: parent; anchors.margins: -2; radius: 5; color: "transparent"; border.width: 2; border.color: Theme.t.accent; z: 9 }
                                    color: hit ? win.hot : (Math.floor(index / 4) % 2 ? (Theme.t.dark ? "#16FFFFFF" : "#0E000000") : (Theme.t.dark ? "#0AFFFFFF" : "#06000000"))
                                    border.width: Math.floor((Backend.position - (win.reg.start || 0)) * 4) === index ? 1 : 0; border.color: "#FFFFFF"
                                    MouseArea { anchors.fill: parent; onClicked: Backend.toggleStep(win.reg.id, dRow.modelData, index) } } } } } } } }

        // ---- the drummer
        Item { id: drummerPane; objectName: "drummerPane"; visible: win.benchKind === "drummer"; x: 16; y: 48; width: parent.width - 32; height: parent.height - 60
            readonly property var d: win.selTrack && win.selTrack.drummer ? win.selTrack.drummer : ({ style: "pop", complexity: 0.5, loudness: 0.5, fills: 0.4 })
            Label { visible: !win.selTrack || win.selTrack.kind !== "drummer"; anchors.centerIn: parent; secondary: true; text: "Pick a drummer track to set how it plays." }
            Row { visible: !!win.selTrack && win.selTrack.kind === "drummer"; spacing: 24; height: parent.height
                // the pad: simple to complex across, soft to loud up
                Rectangle { id: pad; objectName: "drummerPad"; width: Math.min(360, parent.height * 1.5); height: parent.height - 8; radius: 14
                    gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: Qt.rgba(1, 0.77, 0.24, 0.10) } GradientStop { position: 1; color: Qt.rgba(1, 0.42, 0.24, 0.30) } }
                    border.width: 1; border.color: Theme.t.islandLine
                    Label { x: 10; anchors.bottom: parent.bottom; anchors.bottomMargin: 6; text: "Simple"; font.pixelSize: 10; secondary: true }
                    Label { anchors { right: parent.right; rightMargin: 10; bottom: parent.bottom; bottomMargin: 6 } text: "Complex"; font.pixelSize: 10; secondary: true }
                    Label { x: 10; y: 6; text: "Loud"; font.pixelSize: 10; secondary: true }
                    Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "Soft"; font.pixelSize: 10; secondary: true; anchors.verticalCenterOffset: parent.height * 0.4 - 10; visible: false }
                    Rectangle { x: drummerPane.d.complexity * (pad.width - 26); y: (1 - drummerPane.d.loudness) * (pad.height - 26); width: 26; height: 26; radius: 13; color: "#FFC53D"; border.width: 3; border.color: "#FFFFFF" }
                    MouseArea { anchors.fill: parent; preventStealing: true
                        function put(m) { var cx = Math.max(0, Math.min(1, (m.x - 13) / (pad.width - 26))), cy = Math.max(0, Math.min(1, 1 - (m.y - 13) / (pad.height - 26)))
                            Backend.setDrummer(win.selTrack.id, "complexity", cx); Backend.setDrummer(win.selTrack.id, "loudness", cy) }
                        onPressed: function (m) { put(m) } onReleased: function (m) { put(m) } } }
                Column { width: parent.width - pad.width - 24; spacing: 10
                    Label { text: "STYLE"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Flow { width: parent.width; spacing: 4
                        Repeater { model: [["pop", "Pop"], ["rock", "Rock"], ["hiphop", "Hip Hop"], ["house", "House"], ["funk", "Funk"], ["trap", "Trap"]]
                            Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: drummerPane.d.style === modelData[0]; onClicked: Backend.setDrummer(win.selTrack.id, "style", modelData[0]) } } }
                    Label { text: "FILLS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Meter { width: Math.min(300, parent.width); interactive: true; value: drummerPane.d.fills; onMoved: function (v) { Backend.setDrummer(win.selTrack.id, "fills", v) } }
                    Label { text: "KIT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Flow { width: parent.width; spacing: 4
                        Repeater { model: [["drums", "Studio"], ["electronic", "Electronic"], ["vintage", "Vintage"]]
                            Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: win.selTrack && win.selTrack.instrument && win.selTrack.instrument.id === modelData[0]
                                onClicked: Backend.setInstrument(win.selTrack.id, modelData[0]) } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Drag on the pad: further right plays busier (ghost notes, open hats, extra kicks), higher hits harder. A fill comes every fourth bar. Its regions change as you do; edit one in the drum grid to make it yours." } } } }

        // ---- Smart Controls: the instrument, its sound, its effects
        Flickable { id: smartPane; objectName: "smartPane"; visible: win.benchKind === "smart"; x: 16; y: 46; width: parent.width - 32; height: parent.height - 54; clip: true
            contentWidth: smartRow.width; boundsBehavior: Flickable.StopAtBounds
            property var controls: win.selTrack ? Backend.smartControls(win.selTrack.id) : []
            property var fx: win.selTrack ? Backend.effectsOf(win.selTrack.id) : []
            Connections { target: Backend; function onChanged() { if (win.selTrack) { smartPane.controls = Backend.smartControls(win.selTrack.id); smartPane.fx = Backend.effectsOf(win.selTrack.id) } } }
            Row { id: smartRow; spacing: 18; height: parent.height
                // a microphone's track: hearing yourself as you record (in Smart Controls, where the recording is set up)
                Column { visible: !!win.selTrack && win.selTrack.kind === "audio"; width: 220; spacing: 8
                    Label { text: "Recording"; font.pixelSize: 15; font.weight: Font.DemiBold }
                    Row { height: 30; Seg { objectName: "monitorBtn"; icon: "headphones"; text: "Hear Myself"; tip: "Hear the microphone as you record (use headphones, or it howls)"
                        on: Backend.monitor; onClicked: Backend.setMonitor(!Backend.monitor) } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: "Use headphones: with speakers it howls." } }
                Column { visible: !!win.selTrack && win.selTrack.kind !== "audio" && win.selTrack.kind !== "stack"; width: 200; spacing: 8
                    readonly property bool sampler: !!(win.selTrack && win.selTrack.instrument && win.selTrack.instrument.id === "sampler")
                    Label { width: parent.width; elide: Text.ElideRight; text: win.selTrack ? win.selTrack.instName : ""; font.pixelSize: 15; font.weight: Font.DemiBold }
                    Label { text: win.selTrack ? win.selTrack.family : ""; secondary: true; font.pixelSize: 11 }
                    Btn { text: "Change Instrument…"; onClicked: win.drawer = "library" }
                    // freezing (the track played from a recording of itself) and bouncing it to a sound of its own
                    Row { spacing: 4; height: 30
                        Seg { objectName: "freezeBtn"; anchors.verticalCenter: undefined; on: !!win.selTrack && win.selTrack.frozenState === "on"
                            text: !win.selTrack ? "" : win.selTrack.frozenState === "busy" ? "Working…" : win.selTrack.frozenState === "on" ? "❄ Frozen" : win.selTrack.frozenState === "stale" ? "❄ Freeze again" : "❄ Freeze"
                            tip: "Play it from a recording of itself: light on the computer (its fader, pan and sends still work)"
                            onClicked: if (win.selTrack.frozenState === "on") Backend.unfreezeTrack(win.selTrack.id); else if (win.selTrack.frozenState !== "busy") Backend.freezeTrack(win.selTrack.id) }
                        Seg { objectName: "bounceBtn"; anchors.verticalCenter: undefined; text: "Bounce in Place"; tip: "Its sound, effects and all, on an audio track of its own; this one is muted"
                            onClicked: if (win.selTrack.frozenState !== "busy") Backend.bounceTrack(win.selTrack.id) } }
                    Btn { objectName: "instPluginBtn"; visible: !!(win.selTrack && win.selTrack.instrument && win.selTrack.instrument.id === "plugin"); text: "Controls & Presets…"
                        onClicked: win.pluginPanel = { tid: win.selTrack.id, index: -1, uri: win.selTrack.instrument.uri, name: win.selTrack.instrument.name } }
                    // the sampler: its root note and how it plays
                    Row { visible: parent.sampler; spacing: 4; height: 28
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Its note"; font.pixelSize: 11; secondary: true }
                        Seg { text: "−"; onClicked: Backend.setSampler(win.selTrack.id, "root", win.selTrack.instrument.root - 1) }
                        Label { objectName: "samplerRoot"; anchors.verticalCenter: parent.verticalCenter; width: 40; horizontalAlignment: Text.AlignHCenter; font.family: Theme.t.fontMono
                            text: parent.parent.sampler ? Backend.noteNames[win.selTrack.instrument.root] : "" }
                        Seg { text: "+"; onClicked: Backend.setSampler(win.selTrack.id, "root", win.selTrack.instrument.root + 1) } }
                    // its start and end: trimmed in steps of a twentieth of the sound
                    Row { visible: parent.sampler; spacing: 4; height: 28
                        readonly property real st: parent.sampler ? (win.selTrack.instrument.start || 0) : 0
                        readonly property real en: parent.sampler ? (win.selTrack.instrument.end === undefined ? 1 : win.selTrack.instrument.end) : 1
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Starts"; font.pixelSize: 11; secondary: true }
                        Seg { text: "−"; tip: "Start earlier"; onClicked: Backend.setSampler(win.selTrack.id, "start", parent.st - 0.05) }
                        Label { objectName: "samplerStart"; anchors.verticalCenter: parent.verticalCenter; width: 34; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 11; text: Math.round(parent.st * 100) + "%" }
                        Seg { text: "+"; tip: "Start later"; onClicked: Backend.setSampler(win.selTrack.id, "start", parent.st + 0.05) }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Ends"; font.pixelSize: 11; secondary: true }
                        Seg { text: "−"; tip: "End sooner"; onClicked: Backend.setSampler(win.selTrack.id, "end", parent.en - 0.05) }
                        Label { objectName: "samplerEnd"; anchors.verticalCenter: parent.verticalCenter; width: 34; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 11; text: Math.round(parent.en * 100) + "%" }
                        Seg { text: "+"; tip: "End later"; onClicked: Backend.setSampler(win.selTrack.id, "end", parent.en + 0.05) } }
                    Chips { visible: parent.sampler; width: parent.width; items: [["held", "Held"], ["oneshot", "One shot"]]; current: parent.sampler ? (win.selTrack.instrument.mode || "held") : ""
                        onChosen: function (id) { Backend.setSamplerMode(win.selTrack.id, id) } }
                    Rectangle { width: parent.width; height: 46; radius: 10; color: dropS.containsDrag ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.25) : "transparent"
                        border.width: 1; border.color: dropS.containsDrag ? win.hot : Theme.t.islandLine
                        Label { anchors.fill: parent; anchors.margins: 6; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; font.pixelSize: 10; secondary: true
                            text: "Drop a sound here to play it across the keys (a sampler)" }
                        DropArea { id: dropS; anchors.fill: parent; keys: ["text/uri-list"]; onDropped: function (d) { if (d.hasUrls) { Backend.makeSampler(win.selTrack.id, d.urls[0]); d.accept() } } } } }
                // MIDI effects: chords and the arpeggiator
                Column { objectName: "midiFxPane"; visible: !!win.selTrack && win.selTrack.kind === "instrument" && win.selTrack.family !== "Drums"; width: 300; spacing: 5
                    readonly property var arp: (win.selTrack && win.selTrack.midiFx && win.selTrack.midiFx.arp) || ({ on: false, mode: "up", rate: 0.25, octaves: 1 })
                    readonly property var chord: (win.selTrack && win.selTrack.midiFx && win.selTrack.midiFx.chord) || ({ on: false, shape: "major" })
                    Row { spacing: 8; height: 26
                        Toggle { objectName: "arpToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.arp.on; onToggled: function (v) { Backend.setMidiFx(win.selTrack.id, "arp", "on", v) } }
                        Heading { anchors.verticalCenter: parent.verticalCenter; text: "ARPEGGIATOR" } }
                    Chips { visible: !!parent.arp.on; width: parent.width; items: Backend.arpModes.map(function (m) { return [m.id, m.name] }); current: parent.arp.mode || "up"
                        onChosen: function (id) { Backend.setMidiFx(win.selTrack.id, "arp", "mode", id) } }
                    Chips { visible: !!parent.arp.on; width: parent.width; items: [[0.5, "1/8"], [0.25, "1/16"], [0.125, "1/32"], [1 / 3, "1/8T"]]; current: String(parent.arp.rate || 0.25)
                        onChosen: function (id) { Backend.setMidiFx(win.selTrack.id, "arp", "rate", parseFloat(id)) } }
                    Chips { visible: !!parent.arp.on; width: parent.width; items: [[1, "1 octave"], [2, "2"], [3, "3"]]; current: String(parent.arp.octaves || 1)
                        onChosen: function (id) { Backend.setMidiFx(win.selTrack.id, "arp", "octaves", parseInt(id)) } }
                    Row { spacing: 8; height: 26
                        Toggle { objectName: "chordToggle"; anchors.verticalCenter: parent.verticalCenter; on: !!parent.parent.chord.on; onToggled: function (v) { Backend.setMidiFx(win.selTrack.id, "chord", "on", v) } }
                        Heading { anchors.verticalCenter: parent.verticalCenter; text: "CHORD TRIGGER" } }
                    Chips { visible: !!parent.chord.on; width: parent.width; items: Backend.chordShapes.map(function (m) { return [m.id, m.name] }); current: parent.chord.shape || "major"
                        onChosen: function (id) { Backend.setMidiFx(win.selTrack.id, "chord", "shape", id) } }
                    Label { visible: !parent.arp.on && !parent.chord.on; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 10
                        text: "One finger plays a chord; held notes play one at a time, in time." } }
                // the instrument's own knobs
                Repeater { model: smartPane.controls
                    Column { required property var modelData; width: 86; spacing: 6
                        Canvas { id: knobC; width: 64; height: 64; anchors.horizontalCenter: parent.horizontalCenter
                            readonly property real v: (modelData.value - modelData.low) / Math.max(1e-6, modelData.high - modelData.low)
                            onVChanged: requestPaint()
                            onPaint: { var c = getContext("2d"); c.reset(); var a0 = Math.PI * 0.75, a1 = Math.PI * 2.25
                                c.lineWidth = 6; c.lineCap = "round"; c.strokeStyle = Theme.t.dark ? "rgba(255,255,255,0.1)" : "rgba(0,0,0,0.1)"; c.beginPath(); c.arc(32, 32, 26, a0, a1); c.stroke()
                                c.strokeStyle = win.hot; c.beginPath(); c.arc(32, 32, 26, a0, a0 + (a1 - a0) * Math.max(0, Math.min(1, v))); c.stroke()
                                c.fillStyle = Theme.t.dark ? "#2A2D33" : "#FFFFFF"; c.beginPath(); c.arc(32, 32, 18, 0, Math.PI * 2); c.fill() }
                            MouseArea { anchors.fill: parent; preventStealing: true; cursorShape: Qt.SizeVerCursor; property real y0: 0; property real v0: 0
                                onPressed: function (m) { y0 = m.y; v0 = knobC.v }
                                onPositionChanged: function (m) { var v = Math.max(0, Math.min(1, v0 + (y0 - m.y) / 140)); Backend.setSmart(win.selTrack.id, modelData.key, modelData.low + v * (modelData.high - modelData.low)) } } }
                        Label { anchors.horizontalCenter: parent.horizontalCenter; text: modelData.name; font.pixelSize: 11 } } }
                Rectangle { width: 1; height: parent.height - 10; color: Theme.t.islandLine; visible: !!win.selTrack }
                // sends
                Column { visible: !!win.selTrack; width: 150; spacing: 6
                    Label { text: "SPACE"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Label { text: "Reverb"; font.pixelSize: 11 }
                    Meter { width: 140; interactive: true; value: win.selTrack ? win.selTrack.reverb : 0; onMoved: function (v) { Backend.setTrack(win.selTrack.id, "reverb", v) } }
                    Label { text: "Echo"; font.pixelSize: 11 }
                    Meter { width: 140; interactive: true; value: win.selTrack ? win.selTrack.echo : 0; onMoved: function (v) { Backend.setTrack(win.selTrack.id, "echo", v) } }
                    Label { text: "Pan"; font.pixelSize: 11 }
                    Meter { width: 140; interactive: true; value: win.selTrack ? (win.selTrack.pan + 1) / 2 : 0.5; onMoved: function (v) { Backend.setTrack(win.selTrack.id, "pan", Math.abs(v - 0.5) < 0.04 ? 0 : v * 2 - 1) } }
                    // where it goes: the master, or a stack
                    Heading { visible: !!win.selTrack && win.selTrack.kind !== "stack" && Backend.stacks.length > 0; text: "PLAYS INTO"; topPadding: 4 }
                    Chips { objectName: "outputChips"; visible: !!win.selTrack && win.selTrack.kind !== "stack" && Backend.stacks.length > 0; width: 150
                        items: [["", "Master"]].concat(Backend.stacks.map(function (x) { return [x.id, x.name] })); current: win.selTrack ? win.selTrack.output : ""
                        onChosen: function (id) { Backend.setOutput(win.selTrack.id, id) } }
                    Seg { objectName: "duckBtn"; visible: !!win.selTrack && win.selTrack.kind !== "stack"; anchors.verticalCenter: undefined; text: "Duck Under…"; on: win.duckMenu
                        tip: "Dip whenever another track plays (the bass under the kick)"; onClicked: win.duckMenu = !win.duckMenu }
                    Chips { objectName: "duckChips"; visible: win.duckMenu && !!win.selTrack; width: 150
                        items: Backend.tracks.filter(function (t) { return win.selTrack && t.id !== win.selTrack.id && t.kind !== "stack" }).map(function (t) { return [t.id, t.name] })
                        onChosen: function (id) { Backend.duckUnder(win.selTrack.id, id); win.duckMenu = false } } }
                Rectangle { width: 1; height: parent.height - 10; color: Theme.t.islandLine; visible: !!win.selTrack }
                // the effects, in order
                Repeater { model: smartPane.fx
                    Rectangle { id: fxCard; required property var modelData; required property int index; width: modelData.kind === "plugin" ? 232 : 178; height: smartPane.height - 6; radius: 12
                        color: Theme.t.dark ? "#12FFFFFF" : "#08000000"; border.width: 1; border.color: modelData.on ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.6) : Theme.t.islandLine
                        Row { x: 10; y: 8; spacing: 6
                            Toggle { on: fxCard.modelData.on; onToggled: function (v) { Backend.setEffect(win.selTrack.id, fxCard.index, "on", v) } }
                            Label { text: fxCard.modelData.name; font.weight: Font.DemiBold; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter
                                width: fxCard.width - 86; elide: Text.ElideRight } }
                        Label { visible: fxCard.modelData.kind === "plugin"; x: 10; y: 32; width: parent.width - 20; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                            text: fxCard.modelData.missing ? "Not on this computer: passed through" : [fxCard.modelData.category, fxCard.modelData.author].filter(function (x) { return !!x }).join(" · ") }
                        Pressable { anchors { right: parent.right; rightMargin: 6 } y: 8; width: 22; height: 22; radius: 6; onClicked: Backend.removeEffect(win.selTrack.id, fxCard.index)
                            Glyph { anchors.centerIn: parent; name: "x"; size: 10 } }
                        Column { x: 10; y: fxCard.modelData.kind === "plugin" ? 52 : 42; width: parent.width - 20; spacing: 3; opacity: fxCard.modelData.on ? 1 : 0.5
                            // a plugin: its first controls here, all of them (and its presets) a click away
                            Repeater { model: fxCard.modelData.kind === "plugin" && !fxCard.modelData.missing
                                              ? Backend.pluginControls(fxCard.modelData.uri).slice(0, Math.max(1, Math.floor((fxCard.height - 110) / 42))) : []
                                PluginKnob { required property var modelData; width: parent.width; c: modelData; value: fxCard.modelData.params[modelData.symbol]
                                    onPicked: function (v) { Backend.setPluginParam(win.selTrack.id, fxCard.index, modelData.symbol, v) } } }
                            Seg { objectName: "pluginMore"; visible: fxCard.modelData.kind === "plugin" && !fxCard.modelData.missing; anchors.verticalCenter: undefined; text: "All Controls & Presets…"
                                onClicked: win.pluginPanel = { tid: win.selTrack.id, index: fxCard.index, uri: fxCard.modelData.uri, name: fxCard.modelData.name } }
                            Repeater { model: ({ eq: [["low", "Low", -12, 12], ["mid", "Middle", -12, 12], ["high", "High", -12, 12]], comp: [["threshold", "Threshold", -48, 0], ["ratio", "Ratio", 1, 12], ["makeup", "Make-up", 0, 18]],
                                                 drive: [["amount", "Amount", 0, 1], ["tone", "Tone", 0, 1]], chorus: [["rate", "Speed", 0.1, 3], ["depth", "Depth", 0, 1], ["mix", "Mix", 0, 1]],
                                                 delay: [["feedback", "Repeats", 0, 0.9], ["mix", "Mix", 0, 1]], filter: [["cutoff", "Cutoff", 100, 12000], ["res", "Resonance", 0.5, 8]] })[fxCard.modelData.kind] || []
                                Column { required property var modelData; width: parent.width; spacing: 1
                                    Label { text: modelData[1] + "  " + Number(fxCard.modelData.params[modelData[0]]).toFixed(Math.abs(modelData[3]) > 20 ? 0 : 1); font.pixelSize: 10; secondary: true }
                                    Meter { width: parent.width; interactive: true; value: (fxCard.modelData.params[modelData[0]] - modelData[2]) / (modelData[3] - modelData[2])
                                        onMoved: function (v) { Backend.setEffect(win.selTrack.id, fxCard.index, modelData[0], modelData[2] + v * (modelData[3] - modelData[2])) } } } }
                            // a compressor can listen to another track (sidechain)
                            Label { visible: fxCard.modelData.kind === "comp"; text: "Listens to"; font.pixelSize: 10; secondary: true; topPadding: 2 }
                            Chips { visible: fxCard.modelData.kind === "comp"; width: parent.width
                                items: [["", "Itself"]].concat(Backend.tracks.filter(function (t) { return win.selTrack && t.id !== win.selTrack.id && t.kind !== "stack" }).map(function (t) { return [t.id, t.name] }))
                                current: fxCard.modelData.params.key || ""; onChosen: function (id) { Backend.setEffect(win.selTrack.id, fxCard.index, "key", id) } }
                            Flow { visible: fxCard.modelData.kind === "delay"; width: parent.width; spacing: 2
                                Repeater { model: [[0.5, "1/8"], [0.75, "1/8."], [1, "1/4"], [1.5, "1/4."]]
                                    Seg { required property var modelData; anchors.verticalCenter: undefined; text: modelData[1]; on: Math.abs(fxCard.modelData.params.time - modelData[0]) < 1e-3
                                        onClicked: Backend.setEffect(win.selTrack.id, fxCard.index, "time", modelData[0]) } } } } } }
                Column { visible: !!win.selTrack; width: 120; spacing: 4
                    Label { text: "ADD AN EFFECT"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                    Seg { objectName: "addPlugin"; visible: Backend.pluginState !== "none"; anchors.verticalCenter: undefined; on: true
                        text: Backend.pluginState === "finding" ? "Finding plugins…" : "+ Plugin…"
                        tip: "Effects installed on this computer (LV2)"; onClicked: if (Backend.pluginState === "ready") win.pluginBrowser = "effect" }
                    Repeater { model: Backend.effectKinds
                        Seg { required property var modelData; anchors.verticalCenter: undefined; text: "+ " + modelData.name; onClicked: Backend.addEffect(win.selTrack.id, modelData.id) } } } } }

        // ---- the mixer
        // the mastering assistant, beside the mixer: it listens to the song and sets the master to it
        Rectangle { id: masterPane; objectName: "masterPane"; visible: win.benchKind === "mixer"; anchors { right: parent.right; rightMargin: 12 } y: 46; width: 290; height: parent.height - 56; radius: 12
            color: Theme.t.dark ? "#10FFFFFF" : "#08000000"; border.width: 1; border.color: Theme.t.islandLine
            readonly property var m: (win.song.master || {}).mastering || null
            Flickable { anchors.fill: parent; anchors.margins: 1; clip: true; contentHeight: masterCol.height + 20; boundsBehavior: Flickable.StopAtBounds
            Column { id: masterCol; x: 11; y: 9; width: masterPane.width - 24; spacing: 6
                Row { spacing: 8; height: 22
                    Toggle { visible: !!masterPane.m; anchors.verticalCenter: parent.verticalCenter; on: !!masterPane.m && masterPane.m.on; onToggled: function (v) { Backend.setMastering("on", v) } }
                    Heading { anchors.verticalCenter: parent.verticalCenter; text: "MASTERING" } }
                Label { visible: !masterPane.m; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                    text: "Listens to your whole song and sets the master to it: its balance, its width, and as loud as the place it's going wants, never past −1 dB." }
                Chips { width: parent.width; items: [["clean", "Clean"], ["warm", "Warm"], ["punchy", "Punchy"]]; current: masterPane.m ? masterPane.m.character : win.masterChar
                    onChosen: function (id) { if (masterPane.m) Backend.setMastering("character", id); else win.masterChar = id } }
                Chips { width: parent.width; items: [["streaming", "Streaming −14"], ["loud", "Loud −9"], ["podcast", "Podcast −16"]]; current: masterPane.m ? masterPane.m.target : win.masterTarget
                    onChosen: function (id) { if (masterPane.m) Backend.setMastering("target", id); else win.masterTarget = id } }
                Btn { objectName: "masterBtn"; visible: !masterPane.m; text: Backend.mastering ? "Listening…" : "Master My Song"; onClicked: if (!Backend.mastering) Backend.masterSong(win.masterChar, win.masterTarget) }
                Label { visible: !!masterPane.m; font.pixelSize: 12; font.weight: Font.DemiBold
                    text: masterPane.m ? masterPane.m.before + "  →  " + masterPane.m.after + " LUFS" : "" }
                // what it set: each band, the width
                Repeater { model: masterPane.m ? Backend.masterBands : []
                    Row { required property string modelData; required property int index; spacing: 6; height: 14
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 70; text: modelData; font.pixelSize: 10; secondary: true }
                        Item { anchors.verticalCenter: parent.verticalCenter; width: 120; height: 6
                            Rectangle { anchors.centerIn: parent; width: 1; height: 10; color: Theme.t.text; opacity: 0.3 }
                            Rectangle { readonly property real g: masterPane.m.eq[index]; height: 6; radius: 3; color: win.hot
                                width: Math.abs(g) / 4 * 60; x: g >= 0 ? 60 : 60 - width } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: (masterPane.m.eq[index] > 0 ? "+" : "") + masterPane.m.eq[index].toFixed(1) + " dB"; font.pixelSize: 10 } } }
                Label { visible: !!masterPane.m; font.pixelSize: 10; secondary: true
                    text: masterPane.m ? "Width " + Math.round(masterPane.m.width * 100) + " %  ·  gain " + (masterPane.m.gain > 0 ? "+" : "") + masterPane.m.gain.toFixed(1) + " dB" : "" }
                Row { visible: !!masterPane.m; spacing: 4; height: 30
                    Seg { text: Backend.mastering ? "Listening…" : "Listen Again"; tip: "After changing the song"; onClicked: if (!Backend.mastering) Backend.masterSong(masterPane.m.character, masterPane.m.target) }
                    Seg { icon: "trash"; danger: true; tip: "Take it off"; onClicked: Backend.removeMastering() } }
                // a finished song to master toward, and to hear in place of yours, as loud
                Item { width: 1; height: 6 }
                Heading { text: "REFERENCE" }
                Column { objectName: "referenceBox"; width: parent.width; spacing: 6
                    readonly property var r: (win.song.master || {}).reference || null
                    Label { visible: !parent.r; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true
                        text: "A finished song that sounds the way you'd like yours to: mastering moves your balance toward it, and you can hear it in your song's place, just as loud, to compare." }
                    Btn { objectName: "referenceBtn"; visible: !parent.r; text: Backend.referencing ? "Listening…" : "Choose a Song…"
                        onClicked: if (!Backend.referencing) Picker.open("A song to compare with", [["Songs", "*.wav *.flac *.mp3 *.ogg *.m4a *.aac *.opus *.aiff"]], function (paths) { if (paths.length) Backend.setReference(paths[0]) }) }
                    Label { visible: !!parent.r; width: parent.width; elide: Text.ElideRight; font.pixelSize: 12; font.weight: Font.DemiBold; text: parent.r ? parent.r.name : "" }
                    Label { visible: !!parent.r; font.pixelSize: 10; secondary: true; text: parent.r ? parent.r.loud + " LUFS  ·  yours " + (masterPane.m && masterPane.m.on ? masterPane.m.after : parent.r.songLoud) + " LUFS" : "" }
                    Row { visible: !!parent.r; spacing: 8; height: 30
                        Toggle { objectName: "hearRefToggle"; anchors.verticalCenter: parent.verticalCenter; on: Backend.hearingReference; onToggled: function (v) { Backend.hearReference(v) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; width: 200; wrapMode: Text.WordWrap; font.pixelSize: 11; text: Backend.hearingReference ? "Hearing the reference (as loud as yours)" : "Hear it in place of your song" } }
                    Row { visible: !!parent.r; spacing: 4; height: 30
                        Seg { objectName: "likeRefBtn"; text: Backend.mastering ? "Listening…" : "Master Like It"; tip: "Its balance and its loudness"
                            onClicked: if (!Backend.mastering) Backend.masterSong(masterPane.m ? masterPane.m.character : win.masterChar, "reference") }
                        Seg { icon: "trash"; danger: true; tip: "Take the reference away"; onClicked: Backend.removeReference() } } } } } }
        ListView { id: mixer; objectName: "mixerStrips"; visible: win.benchKind === "mixer"; x: 12; y: 46; width: parent.width - 24 - masterPane.width - 10; height: parent.height - 56; orientation: ListView.Horizontal; spacing: 6; clip: true
            boundsBehavior: Flickable.StopAtBounds
            readonly property var list: Backend.tracks
            model: list.length + 1
            delegate: Rectangle { id: strip; required property int index; readonly property var t: index < mixer.list.length ? mixer.list[index] : null
                width: 84; height: mixer.height; radius: 12; color: Theme.t.dark ? "#121419" : "#F3F4F7"; border.width: 1; border.color: strip.t && Backend.selectedTrack === strip.t.id ? strip.t.colour : Theme.t.islandLine
                readonly property real vol: strip.t ? strip.t.volume : (Backend.song.master ? Backend.song.master.volume || 0 : 0)
                readonly property real lvl: Backend.levels[strip.t ? strip.t.id : "master"] || 0
                function pos(db) { return Math.pow((db + 60) / 66, 1.6) }
                Rectangle { width: parent.width; height: 4; radius: 2; color: strip.t ? strip.t.colour : win.hot }
                Label { x: 6; y: 10; width: parent.width - 12; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; text: strip.t ? (strip.t.name || "") : "Master"; font.pixelSize: 11; font.weight: Font.DemiBold }
                Label { x: 6; y: 26; width: parent.width - 12; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 9; secondary: true; font.family: Theme.t.fontMono; elide: Text.ElideRight
                    text: (strip.vol > 0 ? "+" : "") + strip.vol.toFixed(1) + " dB" + (strip.t && strip.t.outputName ? " → " + strip.t.outputName : "") }
                // the master's loudness as it plays: short-term LUFS (what streaming and consoles measure), and whether it went over
                MouseArea { visible: !strip.t; x: 4; width: parent.width - 8; height: 42; anchors { bottom: parent.bottom; bottomMargin: 4 } onClicked: Backend.resetLoudness() }
                Column { objectName: "loudness"; visible: !strip.t; x: 4; width: parent.width - 8; anchors { bottom: parent.bottom; bottomMargin: 6 } spacing: 0
                    readonly property var now: Backend.loudnessNow
                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 11; font.family: Theme.t.fontMono; font.weight: Font.DemiBold
                        text: parent.now.s <= -69.9 ? "– LUFS" : parent.now.s.toFixed(1) + " LUFS" }
                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 9; font.family: Theme.t.fontMono; secondary: true
                        text: "whole " + (parent.now.i <= -69.9 ? "–" : parent.now.i.toFixed(1)) }
                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 9; font.family: Theme.t.fontMono; color: parent.now.over ? Theme.t.danger : Theme.t.text_secondary
                        text: parent.now.over ? "OVER" : "peak " + (parent.now.peak <= -119 ? "–" : parent.now.peak.toFixed(1)) }
                }
                Item { x: 12; y: 46; width: parent.width - 24; height: parent.height - 46 - (strip.t ? 40 : 52)
                    Rectangle { x: 0; width: 6; height: parent.height; radius: 3; color: Theme.t.dark ? "#1F232B" : "#E1E4EA"
                        Rectangle { anchors.bottom: parent.bottom; width: parent.width; radius: 3; height: parent.height * Math.min(1, strip.lvl)
                            gradient: Gradient { GradientStop { position: 0; color: "#FF5A4F" } GradientStop { position: 0.15; color: "#F5C542" } GradientStop { position: 0.35; color: "#3DDC84" } GradientStop { position: 1; color: "#2BAA5A" } } } }
                    Rectangle { x: parent.width / 2 + 4; width: 4; height: parent.height; radius: 2; color: Theme.t.islandLine }
                    Rectangle { x: parent.width / 2 - 9; width: 30; height: 14; radius: 5; y: (parent.height - height) * (1 - strip.pos(strip.vol)); color: Theme.t.dark ? "#E7E9EE" : "#FFFFFF"; border.width: 1; border.color: Theme.t.islandLine
                        Rectangle { anchors.centerIn: parent; width: 18; height: 2; color: strip.t ? strip.t.colour : win.hot } }
                    MouseArea { anchors.fill: parent; preventStealing: true; cursorShape: Qt.SizeVerCursor
                        function put(m) { var p = Math.max(0, Math.min(1, 1 - (m.y - 7) / (height - 14))), dbv = Math.round((Math.pow(p, 1 / 1.6) * 66 - 60) * 2) / 2
                            if (strip.t) Backend.setTrack(strip.t.id, "volume", dbv); else Backend.setMaster("volume", dbv) }
                        onPressed: function (m) { put(m) } onPositionChanged: function (m) { put(m) }
                        onDoubleClicked: strip.t ? Backend.setTrack(strip.t.id, "volume", 0) : Backend.setMaster("volume", 0) } }
                Row { visible: !!strip.t; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 8 } spacing: 4
                    Pressable { name: "Mute " + (strip.t ? strip.t.name : ""); width: 26; height: 24; radius: 6; color: strip.t && strip.t.mute ? Theme.t.danger : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.setTrack(strip.t.id, "mute", !strip.t.mute)
                        Text { anchors.centerIn: parent; text: "M"; font.pixelSize: 11; font.weight: Font.Bold; color: strip.t && strip.t.mute ? "#FFFFFF" : Theme.t.text } }
                    Pressable { name: "Solo " + (strip.t ? strip.t.name : ""); width: 26; height: 24; radius: 6; color: strip.t && strip.t.solo ? "#F5C542" : (hovered ? Theme.t.hover : "transparent"); onClicked: Backend.setTrack(strip.t.id, "solo", !strip.t.solo)
                        Text { anchors.centerIn: parent; text: "S"; font.pixelSize: 11; font.weight: Font.Bold; color: strip.t && strip.t.solo ? "#111" : Theme.t.text } } } } }

        // ---- the keyboard
        Item { id: keysPane; objectName: "keysPane"; visible: win.benchKind === "keys"; x: 16; y: 48; width: parent.width - 32; height: parent.height - 60
            Row { id: octRow; spacing: 6; height: 30
                Seg { text: "Octave −"; onClicked: win.octave = Math.max(1, win.octave - 1) }
                Label { anchors.verticalCenter: parent.verticalCenter; text: "C" + win.octave; font.family: Theme.t.fontMono }
                Seg { text: "Octave +"; onClicked: win.octave = Math.min(7, win.octave + 1) }
                Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11
                    text: "  Plays " + (win.selTrack ? win.selTrack.instName || win.selTrack.name : "the selected track") + (Backend.midiInputs.length ? "  ·  MIDI: " + Backend.midiInputs.join(", ") : "") + "  ·  Musical typing: Ctrl+K" } }
            Item { id: piano; y: 40; width: parent.width; height: parent.height - 44
                readonly property int whites: 21
                readonly property real ww: width / whites
                Repeater { model: 21
                    Rectangle { required property int index; readonly property int pitch: 12 * (win.octave + 1) + [0, 2, 4, 5, 7, 9, 11][index % 7] + 12 * Math.floor(index / 7)
                        x: index * piano.ww; width: piano.ww - 2; height: piano.height; radius: 6; color: ma.pressed ? Qt.lighter(win.hot, 1.3) : "#F4F4F6"; border.width: 1; border.color: "#33000000"
                        Text { visible: parent.pitch % 12 === 0; anchors { bottom: parent.bottom; bottomMargin: 6; horizontalCenter: parent.horizontalCenter } text: Backend.noteNames[parent.pitch]; font.pixelSize: 10; color: "#777" }
                        MouseArea { id: ma; anchors.fill: parent; onPressed: Backend.noteOn(parent.pitch, 100); onReleased: Backend.noteOff(parent.pitch) } } }
                Repeater { model: 21
                    Rectangle { required property int index; readonly property int step: index % 7; visible: [0, 1, 3, 4, 5].indexOf(step) >= 0
                        readonly property int pitch: 12 * (win.octave + 1) + [1, 3, 0, 6, 8, 10, 0][step] + 12 * Math.floor(index / 7)
                        x: (index + 1) * piano.ww - piano.ww * 0.3; width: piano.ww * 0.6; height: piano.height * 0.6; radius: 4; z: 2; color: mb.pressed ? win.hot : "#1C1C22"
                        MouseArea { id: mb; anchors.fill: parent; onPressed: Backend.noteOn(parent.pitch, 100); onReleased: Backend.noteOff(parent.pitch) } } } } } }
    Pressable { visible: Backend.hasSong && !win.benchOpen && !win.editing; z: 5; anchors { horizontalCenter: arrange.horizontalCenter; bottom: parent.bottom; bottomMargin: 18 } width: 140; height: 30; radius: 15
        color: hovered ? win.glassHover : win.glass; border.width: 1; border.color: win.glassLine; onClicked: win.benchOpen = true
        Label { anchors.centerIn: parent; text: "Show the Bench"; font.pixelSize: 11 } }

    // ================================================================ loops and instruments, from the right
    Rectangle { id: drawerBox; objectName: "drawer"; visible: Backend.hasSong && win.drawer !== "" && !win.editing; x: parent.width - width - 12; y: 70 + win.rowDown; width: 300; height: parent.height - y - 12; radius: 16
        color: win.glass; border.width: 1; border.color: win.glassLine; clip: true
        Label { x: 16; y: 14; text: win.drawer === "loops" ? "Loops" : "Instruments"; font.pixelSize: 16; font.weight: Font.DemiBold }
        Label { x: 16; y: 36; width: parent.width - 32; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
            text: win.drawer === "loops" ? "Click ▶ to hear one, drag it onto a lane (or press +). They play in your song's key and tempo." : "For " + (win.selTrack ? win.selTrack.name : "the selected track") + "." }
        Flow { visible: win.drawer === "loops"; x: 12; y: 70; width: parent.width - 24; spacing: 3
            Repeater { model: ["All", "Drums", "Bass", "Keys", "Synth", "Strings"]
                Seg { required property string modelData; anchors.verticalCenter: undefined; text: modelData; on: win.loopFamily === modelData; onClicked: win.loopFamily = modelData } } }
        ListView { id: loopList; objectName: "loopList"; visible: win.drawer === "loops"; x: 10; y: 140; width: parent.width - 20; height: parent.height - 150; clip: true; spacing: 4
            model: Backend.loops.filter(function (l) { return win.loopFamily === "All" || l.family === win.loopFamily })
            delegate: Rectangle { id: lp; required property var modelData; width: loopList.width; height: 44; radius: 10; color: dragArea.containsMouse ? Theme.t.hover : (Theme.t.dark ? "#0CFFFFFF" : "#06000000")
                property string loopId: modelData.id
                Drag.active: dragArea.drag.active; Drag.keys: ["loop"]; Drag.source: lp; Drag.hotSpot.x: 20; Drag.hotSpot.y: 20
                Pressable { x: 6; anchors.verticalCenter: parent.verticalCenter; width: 30; height: 30; radius: 15; color: win.hot; onClicked: Backend.previewLoop(lp.modelData.id)
                    Glyph { anchors.centerIn: parent; name: "play"; size: 12; ink: Theme.t.onAccent } }
                Column { x: 44; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 84
                    Label { width: parent.width; elide: Text.ElideRight; text: lp.modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                    Label { text: lp.modelData.family + "  ·  " + lp.modelData.bars + " bars"; font.pixelSize: 10; secondary: true } }
                MouseArea { id: dragArea; x: 40; width: parent.width - 76; height: parent.height; hoverEnabled: true; drag.target: ghost; cursorShape: Qt.OpenHandCursor
                    onReleased: { if (ghost.Drag.target) ghost.Drag.drop(); ghost.x = 0; ghost.y = 0 } }
                Item { id: ghost; width: 120; height: 30; Drag.active: dragArea.drag.active; Drag.keys: ["loop"]; Drag.source: lp; Drag.hotSpot.x: 10; Drag.hotSpot.y: 10
                    Rectangle { visible: dragArea.drag.active; anchors.fill: parent; radius: 8; color: win.hot; opacity: 0.85
                        Label { anchors.centerIn: parent; text: lp.modelData.name; font.pixelSize: 10; color: Theme.t.onAccent } } }
                Pressable { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } width: 28; height: 28; radius: 8
                    onClicked: Backend.addLoop(lp.modelData.id, Backend.selectedTrack, Backend.position)
                    Glyph { anchors.centerIn: parent; name: "plus"; size: 13 } } } }
        Rectangle { visible: win.drawer === "library"; x: 12; y: 66; width: parent.width - 24; height: 50; radius: 12; color: libDrop.containsDrag ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.25) : (Theme.t.dark ? "#0CFFFFFF" : "#06000000")
            border.width: 1; border.color: libDrop.containsDrag ? win.hot : Theme.t.islandLine
            Glyph { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "wand"; size: 16 }
            Label { x: 38; width: parent.width - 48; anchors.verticalCenter: parent.verticalCenter; wrapMode: Text.WordWrap; font.pixelSize: 11
                textFormat: Text.StyledText; text: "<b>Sampler</b>: drop any sound here and play it across the keys, in tune." }
            DropArea { id: libDrop; anchors.fill: parent; keys: ["text/uri-list"]; onDropped: function (d) { if (d.hasUrls) { Backend.makeSampler(win.selTrack ? win.selTrack.id : "", d.urls[0]); d.accept() } } } }
        ListView { id: instList; visible: win.drawer === "library"; x: 10; y: 124; width: parent.width - 20; height: parent.height - 134; clip: true; spacing: 2
            model: Backend.instruments.concat(Backend.pluginInstruments); section.property: "family"
            section.delegate: Label { required property string section; text: section.toUpperCase(); font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 10; leftPadding: 6 }
            delegate: Pressable { required property var modelData; width: instList.width; height: 36; radius: 9
                readonly property bool on: !!(win.selTrack && win.selTrack.instrument && (modelData.uri ? win.selTrack.instrument.uri === modelData.uri : win.selTrack.instrument.id === modelData.id))
                color: on ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.2) : hovered ? Theme.t.hover : "transparent"
                onClicked: if (win.selTrack) { if (modelData.uri) Backend.usePluginInstrument(win.selTrack.id, modelData.uri); else Backend.setInstrument(win.selTrack.id, modelData.id) }
                Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: modelData.kit ? "disc" : "music"; size: 14 }
                Label { x: 34; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12 } } } }

    // which knob an automation lane draws
    MouseArea { anchors.fill: parent; z: 29; visible: win.laneMenu !== null; onClicked: win.laneMenu = null }
    Rectangle { id: laneMenuBox; objectName: "laneMenu"; z: 30; visible: win.laneMenu !== null; x: win.laneMenu ? win.laneMenu.x : 0; y: win.laneMenu ? Math.min(win.laneMenu.y, win.height - height - 10) : 0
        readonly property var opts: win.laneMenu ? Backend.automatable(win.laneMenu.tid) : []
        width: 230; height: Math.min(360, opts.length * 28 + 12); radius: 12; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        ListView { id: laneList; x: 6; y: 6; width: parent.width - 12; height: parent.height - 12; clip: true
            model: laneMenuBox.opts
            delegate: Pressable { required property var modelData; width: laneList.width; height: 28; radius: 7; color: hovered ? Theme.t.hover : "transparent"
                onClicked: { Backend.setTrack(win.laneMenu.tid, "lane", modelData.param); win.laneMenu = null }
                Label { x: 8; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 30; elide: Text.ElideRight; text: modelData.name; font.pixelSize: 11 }
                Rectangle { visible: modelData.drawn; anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } width: 6; height: 6; radius: 3; color: win.hot } } } }

    // ---- plugins: the browser (effects installed on the computer) and a plugin's every control with its presets
    Item { anchors.fill: parent; z: 36; visible: win.pluginBrowser !== ""
        Rectangle { anchors.fill: parent; radius: win.r; color: "#55000000"; MouseArea { anchors.fill: parent; onClicked: win.pluginBrowser = "" } }
        Rectangle { id: browser; objectName: "pluginBrowser"; anchors.centerIn: parent; width: Math.min(parent.width - 80, 640); height: Math.min(parent.height - 80, 560); radius: 18
            color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            MouseArea { anchors.fill: parent }
            readonly property var all: Backend.plugins.filter(function (d) { return d.kind === "effect" })
            readonly property var cats: { var n = {}; all.forEach(function (d) { n[d.category] = (n[d.category] || 0) + 1 })
                return Object.keys(n).sort(function (a, b) { return n[b] - n[a] }).slice(0, 12) }
            readonly property var shown: { var q = pq.text.toLowerCase()
                return all.filter(function (d) { return (win.pluginCat === "All" || d.category === win.pluginCat) && (!q || (d.name + " " + d.author + " " + d.category).toLowerCase().indexOf(q) >= 0) }) }
            Label { x: 22; y: 18; text: "Add a plugin"; font.pixelSize: 17; font.weight: Font.DemiBold }
            Label { x: 22; y: 42; text: browser.all.length + " effects on this computer"; font.pixelSize: 11; secondary: true }
            Pressable { anchors { right: parent.right; rightMargin: 14 } y: 14; width: 28; height: 28; radius: 8; onClicked: win.pluginBrowser = ""
                Glyph { anchors.centerIn: parent; name: "x"; size: 12 } }
            TextBox { id: pq; objectName: "pluginSearch"; x: 22; y: 68; width: parent.width - 44; placeholder: "Search by name, maker or kind (reverb, compressor, EQ…)" }
            Chips { x: 22; y: 108; width: parent.width - 44; items: [["All", "All"]].concat(browser.cats.map(function (c) { return [c, c] })); current: win.pluginCat
                onChosen: function (id) { win.pluginCat = id } }
            ListView { id: plist; objectName: "pluginList"; x: 14; y: 180; width: parent.width - 28; height: parent.height - 194; clip: true; spacing: 2; model: browser.shown
                delegate: Pressable { required property var modelData; width: plist.width; height: 40; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                    onClicked: { Backend.addPlugin(win.selTrack ? win.selTrack.id : "master", modelData.uri); win.pluginBrowser = "" }
                    Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "sliders"; size: 14 }
                    Column { x: 34; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 44
                        Label { width: parent.width; elide: Text.ElideRight; text: modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Label { width: parent.width; elide: Text.ElideRight; text: [modelData.category, modelData.author].filter(function (x) { return !!x }).join(" · "); font.pixelSize: 10; secondary: true } } }
                Label { anchors.centerIn: parent; visible: plist.count === 0; text: "Nothing by that name"; secondary: true } } } }
    Item { anchors.fill: parent; z: 37; visible: win.pluginPanel !== null
        Rectangle { anchors.fill: parent; radius: win.r; color: "#55000000"; MouseArea { anchors.fill: parent; onClicked: win.pluginPanel = null } }
        Rectangle { id: panel; objectName: "pluginPanel"; anchors.centerIn: parent; width: Math.min(parent.width - 60, 860); height: Math.min(parent.height - 60, 620); radius: 18
            color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            MouseArea { anchors.fill: parent }
            readonly property var pp: win.pluginPanel || ({})
            readonly property var ctrls: win.pluginPanel ? Backend.pluginControls(pp.uri) : []
            readonly property var presets: win.pluginPanel ? Backend.pluginPresets(pp.uri) : []
            property var vals: ({})
            property string preset: ""
            function refresh() { vals = win.pluginPanel ? Backend.pluginValues(pp.tid, pp.index) : ({}); preset = win.pluginPanel ? Backend.pluginPreset(pp.tid, pp.index) : "" }
            onPpChanged: refresh()
            Connections { target: Backend; function onChanged() { if (win.pluginPanel) panel.refresh() } }
            Label { x: 22; y: 18; width: parent.width - 80; elide: Text.ElideRight; text: panel.pp.name || ""; font.pixelSize: 17; font.weight: Font.DemiBold }
            Label { x: 22; y: 42; text: panel.ctrls.length + " controls" + (panel.presets.length ? " · " + panel.presets.length + " presets" : ""); font.pixelSize: 11; secondary: true }
            Pressable { anchors { right: parent.right; rightMargin: 14 } y: 14; width: 28; height: 28; radius: 8; onClicked: win.pluginPanel = null
                Glyph { anchors.centerIn: parent; name: "x"; size: 12 } }
            // presets down the side
            ListView { id: presetList; objectName: "presetList"; visible: panel.presets.length > 0; x: 14; y: 70; width: 190; height: parent.height - 84; clip: true; spacing: 2
                model: panel.presets
                header: Heading { text: "PRESETS"; leftPadding: 8; bottomPadding: 6 }
                delegate: Pressable { required property var modelData; width: presetList.width; height: 30; radius: 8
                    color: panel.preset === modelData ? Qt.rgba(win.hot.r, win.hot.g, win.hot.b, 0.22) : hovered ? Theme.t.hover : "transparent"
                    onClicked: Backend.applyPluginPreset(panel.pp.tid, panel.pp.index, modelData)
                    Label { x: 8; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 16; elide: Text.ElideRight; text: modelData; font.pixelSize: 11 } } }
            TextBox { id: cq; objectName: "controlSearch"; x: presetList.visible ? 218 : 22; y: 70; width: parent.width - x - 22; placeholder: "Find a control" }
            GridView { id: cgrid; objectName: "controlGrid"; x: cq.x; y: 112; width: parent.width - x - 14; height: parent.height - 126; clip: true
                cellWidth: Math.floor(width / Math.max(1, Math.floor(width / 200))); cellHeight: 54
                model: { var q = cq.text.toLowerCase(); return panel.ctrls.filter(function (c) { return !q || c.name.toLowerCase().indexOf(q) >= 0 }) }
                delegate: Item { required property var modelData; width: cgrid.cellWidth; height: cgrid.cellHeight
                    PluginKnob { width: parent.width - 16; c: parent.modelData; value: panel.vals[parent.modelData.symbol] !== undefined ? panel.vals[parent.modelData.symbol] : parent.modelData.default
                        onPicked: function (v) { Backend.setPluginParam(panel.pp.tid, panel.pp.index, parent.modelData.symbol, v) } } } } } }

    Toast { id: toast; z: 50; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 30 } }

    // ================================================================ the sound editor: one recording on its own
    property bool editorEver: false               // kept once made (what it's set to stays as it was)
    onEditingChanged: if (editing) { editorEver = true; sheet = "" }
    Loader { id: editorLoader; objectName: "editorLoader"; anchors.fill: parent; z: 45; active: win.editing || win.editorEver; visible: win.editing; source: "TempoEditor.qml" }

    // ================================================================ sheets: songs, key, export
    Item { anchors.fill: parent; z: 40; visible: win.sheet !== ""
        Rectangle { anchors.fill: parent; radius: win.r; color: Theme.t.scrim; MouseArea { anchors.fill: parent; onClicked: if (Backend.hasSong) win.sheet = "" } }
        Rectangle { anchors.centerIn: parent; width: win.sheet === "songs" || win.sheet === "sfx" ? 760 : win.sheet === "game" ? 680 : 520
            height: win.sheet === "songs" ? Math.min(win.height - 80, 650) : win.sheet === "game" || win.sheet === "sfx" ? Math.min(win.height - 60, 640) : win.sheet === "key" ? 250 : 330; radius: 18
            color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
            MouseArea { anchors.fill: parent }
            Label { x: 24; y: 20; font.pixelSize: 18; font.weight: Font.DemiBold; text: win.sheet === "songs" ? "Make music" : win.sheet === "key" ? "The song's key" : win.sheet === "game" ? "Export for a game" : win.sheet === "sfx" ? "Make a sound effect" : "Share your song" }
            // songs
            Column { visible: win.sheet === "songs"; x: 24; y: 58; width: parent.width - 48; spacing: 12
                Label { text: "NEW SONG"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true }
                TextBox { id: songName; width: 300; placeholder: "Name it (you can change it later)" }
                Flow { width: parent.width; spacing: 10
                    Repeater { model: Backend.templates()
                        Pressable { required property var modelData; width: (parent.width - 30) / 3 - 1; height: 86; radius: 14; color: hovered ? Theme.t.hover : (Theme.t.dark ? "#10FFFFFF" : "#08000000")
                            border.width: 1; border.color: Theme.t.islandLine; onClicked: { Backend.newProject(modelData.id, songName.text); win.sheet = "" }
                            Column { x: 14; y: 12; width: parent.width - 28; spacing: 4
                                Label { text: modelData.name; font.weight: Font.DemiBold }
                                Label { width: parent.width; wrapMode: Text.WordWrap; text: modelData.about; font.pixelSize: 11; secondary: true } } } } }
                Row { spacing: 8; topPadding: 2
                    Label { anchors.verticalCenter: parent.verticalCenter; text: "OR EDIT A RECORDING"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; rightPadding: 6 }
                    Seg { objectName: "openRecording"; icon: "wave"; text: "Open a Recording…"; tip: "Clean up, cut and fix a recording on its own"; onClicked: win.openRecording() }
                    Seg { objectName: "newRecording"; icon: "mic"; text: "Record Something New"; onClicked: { win.sheet = ""; Backend.editor.newRecording() } } }
                Label { visible: songList.count > 0; text: "YOUR SONGS"; font.pixelSize: 10; font.weight: Font.Bold; font.letterSpacing: 1.2; secondary: true; topPadding: 6 }
                ListView { id: songList; width: parent.width; height: Math.min(200, count * 42); clip: true; model: win.sheet === "songs" ? Backend.songs() : []
                    delegate: Pressable { required property var modelData; width: songList.width; height: 40; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: { Backend.openProject(modelData.path); win.sheet = "" }
                        Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "music"; size: 15 }
                        Label { x: 36; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.weight: Font.DemiBold }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: (modelData.tracks === 1 ? "1 track" : modelData.tracks + " tracks") + "  ·  " + modelData.when; font.pixelSize: 11; secondary: true } } } }
            // key
            Column { visible: win.sheet === "key"; x: 24; y: 60; width: parent.width - 48; spacing: 12
                Flow { width: parent.width; spacing: 3
                    Repeater { model: 12
                        Seg { required property int index; anchors.verticalCenter: undefined; text: Backend.noteNames[index].replace(/-?\d+$/, ""); on: win.song.key === index; onClicked: Backend.setSong("key", index) } } }
                Row { spacing: 3
                    Seg { anchors.verticalCenter: undefined; text: "Major"; on: win.song.mode !== "minor"; onClicked: Backend.setSong("mode", "major") }
                    Seg { anchors.verticalCenter: undefined; text: "Minor"; on: win.song.mode === "minor"; onClicked: Backend.setSong("mode", "minor") } }
                Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: "Loops and drummers follow the key. Notes you've written stay where they are." } }
            // export
            Column { visible: win.sheet === "export"; x: 24; y: 60; width: parent.width - 48; spacing: 10
                Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; text: "Saved in Music/Tempo Exports. The mix goes through a limiter, so it never clips." }
                Flow { width: parent.width; spacing: 6
                    Repeater { model: [["wav", "WAV (best)"], ["flac", "FLAC"], ["mp3", "MP3"], ["m4a", "AAC"], ["ogg", "Ogg"], ["iamf", "Eclipsa Audio (IAMF)"], ["stems", "Stems (a WAV per track)"], ["midi", "MIDI"]]
                        Btn { required property var modelData; text: modelData[1]; primary: modelData[0] === "wav"; onClicked: Backend.export(modelData[0]) } } }
                Row { spacing: 6
                    Btn { objectName: "gameButton"; text: "For a Game…"; onClicked: win.sheet = "game" }
                    Btn { objectName: "filmExport"; visible: !!Backend.video.name; text: "The Film, With the Music"; onClicked: Backend.export("video") }
                    Btn { objectName: "filmChoose"; visible: !Backend.video.name; text: "Score a Film…"
                        onClicked: Picker.open("A film to write music for", [["Films", "*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.MP4 *.MOV"]], function (paths) { if (paths.length) { Backend.setVideo(paths[0]); win.sheet = "" } }) } }
                Label { visible: Backend.lastExport !== ""; width: parent.width; elide: Text.ElideMiddle; font.pixelSize: 11; secondary: true; text: "Last: " + Backend.lastExport } }
            // ---- for a game: sections, layers and regions as files an engine takes, loops joined, at one loudness
            Item { id: game; objectName: "gameSheet"; visible: win.sheet === "game"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 60
                property string what: "sections"
                property bool layers: false
                property bool loop: true
                property string format: "wav16"
                property int rate: 48000
                property bool mono: false
                property string level: "lufs-16"
                property bool snake: true
                property var loops: ({})                      // rows whose loop was set by hand
                readonly property var opts: ({ what: what, layers: layers && what !== "regions", loop: loop, format: format, rate: rate, mono: mono, loud: level === "none" ? "none" : level === "peak" ? "peak" : "lufs",
                                               target: level === "peak" ? -1 : level === "lufs-23" ? -23 : -16, names: snake ? "snake" : "as", prefix: gamePrefix.text, folder: gameDir.folder, loops: loops, track: Backend.selectedTrack })
                readonly property var plan: visible && Backend.tracks.length >= 0 ? Backend.gamePlan(opts) : []
                onVisibleChanged: if (visible) { loops = ({}); if (!Backend.sections.length && what === "sections") what = "song" }
                Column { id: gameCol; width: parent.width; spacing: 7
                    Row { spacing: 10; height: 30
                        Label { width: 62; anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "What" }
                        Chips { width: 520; items: [["song", "The whole song"], ["sections", "Each section"], ["regions", "Each region of " + (win.selTrack ? win.selTrack.name : "the selected track")]]; current: game.what; onChosen: function (id) { game.what = id; game.loops = ({}) } } }
                    Row { spacing: 10; height: 30; visible: game.what !== "regions"
                        Item { width: 62; height: 1 }
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: game.loop; onToggled: function (v) { game.loop = v; game.loops = ({}) } }
                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; text: "Loops: the ringing after the last bar is laid under the first" }
                        Item { width: 6; height: 1 }
                        Toggle { anchors.verticalCenter: parent.verticalCenter; on: game.layers; onToggled: function (v) { game.layers = v } }
                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; text: "A file per track" } }
                    Row { spacing: 10; height: 30
                        Label { width: 62; anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "Files" }
                        Chips { width: 300; items: Backend.gameFormats.map(function (f) { return [f.id, f.name.replace(", ", " ").replace(" bit", "").replace(" Vorbis", "")] }); current: game.format; onChosen: function (id) { game.format = id } }
                        Chips { width: 200; items: [[48000, "48 kHz"], [44100, "44.1"], [22050, "22"]]; current: String(game.rate); onChosen: function (id) { game.rate = parseInt(id) } }
                        Seg { text: "Mono"; on: game.mono; onClicked: game.mono = !game.mono } }
                    Row { spacing: 10; height: 30
                        Label { width: 62; anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "Level" }
                        Chips { width: 560; items: [["lufs-16", "−16 LUFS (music, effects)"], ["lufs-23", "−23 LUFS (speech, consoles)"], ["peak", "Peak −1 dB"], ["none", "As it is"]]; current: game.level; onChosen: function (id) { game.level = id } } }
                    Row { spacing: 10; height: 32
                        Label { width: 62; anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 12; text: "Names" }
                        Field { id: gamePrefix; objectName: "gamePrefix"; width: 150; placeholder: "start with: mus_" }
                        Seg { text: "snake_case"; on: game.snake; onClicked: game.snake = !game.snake } }
                    TempoGameFolder { id: gameDir; width: parent.width } }
                ListView { id: planList; objectName: "gamePlan"; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; top: gameCol.bottom; topMargin: 8 } clip: true; boundsBehavior: Flickable.StopAtBounds; model: game.plan; spacing: 1
                    delegate: Rectangle { id: planRow; required property var modelData; width: planList.width - 6; height: 30; radius: 8; color: Qt.alpha(Theme.t.text, 0.04)
                        Label { x: 10; width: parent.width - 220; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; font.family: planRow.modelData.over ? Theme.t.font : Theme.t.fontMono; font.pixelSize: 12; color: planRow.modelData.over ? Theme.t.danger : Theme.t.text; text: planRow.modelData.file }
                        Label { anchors { right: parent.right; rightMargin: 110; verticalCenter: parent.verticalCenter } font.pixelSize: 11; secondary: true; text: planRow.modelData.seconds.toFixed(1) + " s" }
                        Seg { visible: planRow.modelData.canLoop; anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } height: 24; text: planRow.modelData.loop ? "Loops" : "Plays once"; on: planRow.modelData.loop
                            onClicked: { var l = Object.assign({}, game.loops); l[planRow.modelData.key] = !planRow.modelData.loop; game.loops = l } } } }
                Label { visible: planList.count === 0; anchors.centerIn: planList; width: planList.width - 60; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: game.what === "sections" ? "This song has no sections yet. Add some over the bars (Sections), or export the whole song." : game.what === "regions" ? "Select the track whose regions are the sounds: each becomes a file." : "There's nothing to export yet." } }
            // ---- a sound effect from numbers: pick a kind, press it again for another, shape it, add it to the song
            Item { id: fx; objectName: "sfxSheet"; visible: win.sheet === "sfx"; x: 24; y: 56; width: parent.width - 48; height: parent.height - 56 - 60
                property var p: ({})
                property string kind: "coin"
                property var shape: []
                property real secs: 0
                function take(params, play) { p = params; shape = Backend.sfxShape(p, 240); if (play) secs = Backend.sfxPlay(p) }
                function set(key, value) { var q = Object.assign({}, p); q[key] = value; take(q, false); again.restart() }
                Timer { id: again; interval: 250; onTriggered: fx.secs = Backend.sfxPlay(fx.p) }
                onVisibleChanged: if (visible && p.wave === undefined) take(Backend.sfxNew(kind), false)
                Column { width: 250; spacing: 8
                    Heading { text: "A NEW ONE" }
                    Flow { width: parent.width; spacing: 4
                        Repeater { model: Backend.sfxKinds
                            Seg { required property var modelData; objectName: "sfxKind"; anchors.verticalCenter: undefined; text: modelData.name; on: fx.kind === modelData.id; onClicked: { fx.kind = modelData.id; fxName.text = modelData.id === "random" ? "Effect" : modelData.name; fx.take(Backend.sfxNew(modelData.id), true) } } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: "Press a kind again for another of it. They are made from a wave, a slide, an envelope and two filters, as the game-jam tool sfxr makes them." }
                    Row { spacing: 4; height: 30
                        Seg { objectName: "sfxPlay"; icon: "play"; text: "Play"; onClicked: fx.secs = Backend.sfxPlay(fx.p) }
                        Seg { objectName: "sfxMutate"; text: "A Little Different"; onClicked: fx.take(Backend.sfxMutate(fx.p), true) } }
                    Rectangle { width: parent.width; height: 70; radius: 10; color: Theme.t.dark ? "#121419" : "#F3F4F7"
                        Row { anchors { fill: parent; margins: 6 } spacing: 0
                            Repeater { model: fx.shape
                                Item { required property var modelData; width: (parent.width) / Math.max(1, fx.shape.length); height: parent.height
                                    Rectangle { width: Math.max(1, parent.width - 0.3); height: Math.max(1, parent.height * Math.min(1, modelData)); anchors.verticalCenter: parent.verticalCenter; color: win.hot } } } }
                        Label { anchors { right: parent.right; bottom: parent.bottom; margins: 5 } font.pixelSize: 10; secondary: true; text: fx.secs > 0 ? fx.secs.toFixed(2) + " s" : "" } }
                    Heading { text: "WAVE" }
                    Chips { width: parent.width; items: Backend.sfxWaves.map(function (w) { return [w, w.charAt(0).toUpperCase() + w.substring(1)] }); current: fx.p.wave || ""; onChosen: function (id) { fx.set("wave", id) } }
                    Heading { text: "NAME" }
                    Field { id: fxName; objectName: "sfxName"; width: parent.width; text: "Coin"; placeholder: "Coin" } }
                Flickable { x: 270; width: parent.width - 270; height: parent.height; clip: true; contentHeight: knobGrid.height; boundsBehavior: Flickable.StopAtBounds
                    Grid { id: knobGrid; columns: 2; columnSpacing: 18; rowSpacing: 7; width: parent.width - 8
                        Repeater { model: Backend.sfxKnobs
                            Column { id: knob; required property var modelData; width: (knobGrid.width - 18) / 2; spacing: 3
                                readonly property real v: fx.p[modelData.id] === undefined ? 0 : fx.p[modelData.id]
                                Label { font.pixelSize: 11; text: knob.modelData.name + "  " + knob.v.toFixed(2); opacity: knob.modelData.id.indexOf("duty") === 0 && fx.p.wave !== "square" ? 0.4 : 1 }
                                Meter { objectName: "sfxKnob"; width: parent.width; interactive: true; value: (knob.v - knob.modelData.min) / (knob.modelData.max - knob.modelData.min)
                                    onMoved: function (x) { fx.set(knob.modelData.id, Math.round((knob.modelData.min + x * (knob.modelData.max - knob.modelData.min)) * 100) / 100) } } } } } } }
            Label { visible: win.sheet === "game" && Backend.gameBusy !== ""; anchors { left: parent.left; leftMargin: 24; bottom: parent.bottom; bottomMargin: 24 } font.pixelSize: 12; secondary: true; text: Backend.gameBusy }
            Label { visible: win.sheet === "game" && Backend.gameBusy === "" && game.plan.length > 0; anchors { left: parent.left; leftMargin: 24; bottom: parent.bottom; bottomMargin: 24 } width: parent.width - 300; elide: Text.ElideMiddle; font.pixelSize: 11; secondary: true
                readonly property int extra: game.plan.length && game.plan[game.plan.length - 1].over ? 1 : 0
                text: (game.plan.length - extra) + (game.plan.length - extra === 1 ? " file" : " files") + ". Files of the same name there are replaced." }
            Row { anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 16 } spacing: 8
                Btn { objectName: "sfxAdd"; visible: win.sheet === "sfx"; primary: true; text: "Add to the Song"; onClicked: { if (Backend.sfxAdd(fx.p, fxName.text)) win.sheet = "" } }
                Btn { objectName: "gameGo"; visible: win.sheet === "game"; primary: true; enabled: Backend.gameBusy === "" && game.plan.length > 0; text: "Export"; onClicked: { var no = Backend.gameExport(game.opts); if (no) toast.say(no, true) } }
                Btn { visible: Backend.hasSong || win.sheet === "sfx"; text: "Done"; onClicked: win.sheet = Backend.hasSong ? "" : "songs" } } } }
}
