import QtQuick
import Huginn.Animate

// Animate, "the light table": the stage in the middle like a sheet on a lit table, the tools down the left, the
// timeline along the bottom (a row of frames for each layer: keyframes as dots, filled when something's drawn on them,
// Move tweens as violet runs and Morph tweens as green ones, labels for story beats, sound as its waveform, the red
// playhead across them all). Above the timeline: the options for the tool in hand, and a line saying what it does.
// Made to be easy to pick up: a start screen of sizes and starter scenes, Make It Move (ready-made motions), four
// first-run tips; and deep enough for a studio. Enter plays; F5, F6, F7 and F8 work as in Adobe's Animate.
GlassWindow {
    id: win
    objectName: "animateWin"
    title: "Flipbook"; heading: Backend.title + (Backend.editing.sym ? "  ›  " + Backend.editing.name : "")
    width: 1320; height: 880; minimumWidth: 1000; minimumHeight: 660; glow: "top"; padTop: 60; padBottom: 0
    property real cw: 16                                // a frame's width in the timeline (zoomed with − and +)
    readonly property real rowH: 30
    readonly property real names: 236                   // the layers' names column
    // the tools in one column, or two when the window is too short for one
    readonly property int toolCols: 13 * 33 + 2 * 34 + 2 + 16 + 8 > win.height - timeline.height - 64 - 10 ? 2 : 1
    readonly property real toolsRight: 12 + toolCols * 41 + 10
    readonly property var here: Backend.here
    readonly property var chosen: Backend.chosen
    property var menu: null                             // a menu: { x, y, kind }
    property string colourFor: ""                       // the colour popup: "fill" | "stroke" | "bg"
    property bool showMove: false                       // Make It Move
    property bool showEase: false                       // the easing picker
    property bool showLib: false                        // the library of symbols
    property bool showLip: false                        // lip sync
    readonly property var lipInfo: Backend.lipInfo
    property int renaming: -1                           // a layer being renamed
    property string symRenaming: ""
    property bool naming: false                         // the animation being named
    property real textX: 0
    property real textY: 0
    property real textSX: 0
    property real textSize: 72                     // the text tool's size (and what a chosen text is set to)
    property bool rewording: false                 // the text field is changing a chosen text's words, not making one
    Connections { target: Backend; function onTextAsked(was) { win.rewording = true; win.textX = stage.x + stage.width / 2 - 160; win.textY = stage.y + 60; win.typing = true; words.text = was; words.input.forceActiveFocus() } }
    property real textSY: 0
    property bool typing: false
    property int dragRow: -1                            // keyframes being dragged along the timeline: the row, and by how many frames
    property int dragBy: 0
    readonly property bool busy: typing || renaming >= 0 || naming || symRenaming !== "" || labelBox.input.activeFocus
    readonly property var swatches: ["#1B1F24", "#FFFFFF", "#8A9099", "#E5484D", "#FF8A4C", "#FFC46B", "#7BC67E", "#43D9B8", "#2AABEE", "#2F81F7", "#7B61FF", "#E1306C",
                                     "#FFD9A8", "#C68B59", "#7A4A1C", "#FFB3C7", "#B8E0FF", "#2E3A59"]
    readonly property var easeNames: ({ linear: "Steady", "in": "Speed Up", out: "Slow Down", inout: "Smooth", anticipate: "Wind Up", back: "Overshoot",
                                        bounce: "Bounce", elastic: "Spring", custom: "Your Own" })
    readonly property var easeAbout: ({ linear: "The same pace all the way", "in": "Starts slow, ends fast", out: "Starts fast, ends slow", inout: "Slow at both ends",
                                        anticipate: "Backs up a little, then goes", back: "Goes a little past, then settles", bounce: "Lands and bounces",
                                        elastic: "Springs past and wobbles home", custom: "A curve of your own" })
    Connections { target: Backend; function onSaid(msg, bad) { toast.say(msg, bad) } }
    onHereChanged: if (!labelBox.input.activeFocus) labelBox.text = here.label || ""
    onClosing: function (close) { close.accepted = Backend.leaving() }      // (kept open when it can't be saved anywhere)
    function exportAs(kind) { Backend.exportTo(kind, Backend.suggestedExport(kind)) }     // (into Videos or Pictures; the notice says where)
    function saveAs() {
        var asked = Backend.opened
        Picker.save("Save the animation as", Backend.title + ".hanim", [["Animations", "*.hanim"]], function (path, problem) {
            if (problem) toast.say(problem, true)
            // the name, and perhaps the Replace, was for the animation open then: another one isn't written there
            else if (path && Backend.opened !== asked) toast.say("Another animation was opened while you chose a place, so nothing was saved.", true)
            else if (path) Backend.saveAs(path, true)
        })
    }
    function openFile() { Picker.open("Open an animation", [["Animations", "*.hanim"]], function (p) { if (p.length) Backend.open(p[0]) }) }
    function addSound() { Picker.open("Add a sound", [["Sounds", "*.wav *.mp3 *.ogg *.oga *.opus *.flac *.m4a *.aac *.WAV *.MP3"]], function (p) { if (p.length) Backend.addSound(p[0]) }) }

    // the easing, drawn: the same curves as huginn_animate_doc.ease
    function easeVal(t, how, c) {
        t = Math.max(0, Math.min(1, t)); var c1 = 1.70158
        if (how === "in") return t * t
        if (how === "out") return 1 - (1 - t) * (1 - t)
        if (how === "inout") return t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) * (1 - t)
        if (how === "anticipate") return (c1 + 1) * t * t * t - c1 * t * t
        if (how === "back") return 1 + (c1 + 1) * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2)
        if (how === "bounce") { var n = 7.5625, d = 2.75
            if (t < 1 / d) return n * t * t
            if (t < 2 / d) { t -= 1.5 / d; return n * t * t + 0.75 }
            if (t < 2.5 / d) { t -= 2.25 / d; return n * t * t + 0.9375 }
            t -= 2.625 / d; return n * t * t + 0.984375 }
        if (how === "elastic") return (t === 0 || t === 1) ? t : Math.pow(2, -10 * t) * Math.sin((t * 10 - 0.75) * (2 * Math.PI / 3)) + 1
        if (how === "custom" && c) { var lo = 0, hi = 1, s = 0.5
            for (var i = 0; i < 30; i++) { s = (lo + hi) / 2; var x = 3 * c[0] * s * (1 - s) * (1 - s) + 3 * c[2] * s * s * (1 - s) + s * s * s; if (x < t) lo = s; else hi = s }
            return 3 * c[1] * s * (1 - s) * (1 - s) + 3 * c[3] * s * s * (1 - s) + s * s * s }
        return t
    }

    Shortcut { sequence: "Return"; enabled: !win.busy; onActivated: Backend.togglePlay() }
    // (not while a name or label is being typed, nor with a menu open: F6 in a text box isn't a keyframe)
    Shortcut { sequence: "F5"; enabled: win.keysFree; onActivated: Backend.insertFrame() }
    Shortcut { sequence: "Shift+F5"; enabled: win.keysFree; onActivated: Backend.removeFrames() }
    Shortcut { sequence: "F6"; enabled: win.keysFree; onActivated: Backend.insertKeyframe() }
    Shortcut { sequence: "F7"; enabled: win.keysFree; onActivated: Backend.insertBlankKeyframe() }
    Shortcut { sequence: "F8"; enabled: win.keysFree; onActivated: Backend.makeSymbol() }
    Shortcut { sequence: "D"; enabled: !win.busy; onActivated: Backend.newDrawing() }
    Shortcut { sequence: ","; enabled: !win.busy; onActivated: Backend.goTo(Backend.frame - 1) }
    Shortcut { sequence: "."; enabled: !win.busy; onActivated: Backend.goTo(Backend.frame + 1) }
    Shortcut { sequence: "Home"; enabled: !win.busy; onActivated: Backend.goTo(0) }
    Shortcut { sequence: "End"; enabled: !win.busy; onActivated: Backend.goTo(Backend.length - 1) }
    Shortcut { sequences: [StandardKey.Undo]; enabled: !win.busy; onActivated: Backend.undo() }
    Shortcut { sequences: [StandardKey.Redo, "Ctrl+Shift+Z"]; enabled: !win.busy; onActivated: Backend.redo() }
    Shortcut { sequences: [StandardKey.Save]; onActivated: Backend.save() }
    Shortcut { sequence: "Ctrl+Shift+S"; enabled: win.keysFree; onActivated: win.saveAs() }
    Shortcut { sequence: "Ctrl+D"; enabled: !win.busy; onActivated: Backend.duplicateChosen() }
    Shortcut { sequences: [StandardKey.SelectAll]; enabled: !win.busy; onActivated: Backend.selectAll() }
    Shortcut { sequence: "Ctrl+N"; enabled: win.keysFree; onActivated: Backend.showStartScreen() }
    Shortcut { sequence: "Ctrl+O"; enabled: win.keysFree; onActivated: win.openFile() }
    Shortcut { sequence: "Ctrl+Alt+C"; enabled: win.keysFree; onActivated: Backend.copyFrames() }
    Shortcut { sequence: "Ctrl+Alt+V"; enabled: win.keysFree; onActivated: Backend.pasteFrames() }
    Shortcut { sequence: "Ctrl+0"; onActivated: stage.fitView() }
    Shortcut { sequences: ["Ctrl+=", "Ctrl++"]; onActivated: stage.zoomIn() }
    Shortcut { sequence: "Ctrl+-"; onActivated: stage.zoomOut() }
    Shortcut { sequence: "Escape"; enabled: Backend.editing.sym !== undefined && !win.busy && win.menu === null; onActivated: Backend.leaveSymbol() }
    Shortcut { sequence: "Escape"; enabled: win.menu !== null; onActivated: win.menu = null }          // Escape closes a menu first
    readonly property bool keysFree: !win.busy && win.menu === null && !win.typingText
    // a tool's letter works wherever the keyboard is (a button clicked last, the timeline), not only on the stage
    Repeater { model: Object.keys(Backend.toolKeys)
        Item { required property string modelData
            Shortcut { sequence: Backend.toolKeys[parent.modelData]; enabled: win.keysFree; onActivated: Backend.setTool(parent.modelData) } } }

    // a tool: its picture, and its name and key on hover
    component Tool: Pressable {
        id: tb
        property string tool: ""
        property string icon: ""
        property string tip: ""
        readonly property bool on: Backend.tool === tool
        objectName: "tool-" + tool
        width: 40; height: 33; radius: 10
        color: on ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"
        onClicked: Backend.setTool(tool)
        Glyph { visible: tb.icon !== ""; anchors.centerIn: parent; name: tb.icon; size: 17; ink: tb.on ? Theme.t.onAccent : Theme.t.icon }
        Rectangle { visible: tb.tool === "rect"; anchors.centerIn: parent; width: 16; height: 12; radius: 2; color: "transparent"; border.width: 2; border.color: tb.on ? Theme.t.onAccent : Theme.t.icon }
        Rectangle { visible: tb.tool === "ellipse"; anchors.centerIn: parent; width: 16; height: 16; radius: 8; color: "transparent"; border.width: 2; border.color: tb.on ? Theme.t.onAccent : Theme.t.icon }
        Rectangle { visible: tb.tool === "line"; anchors.centerIn: parent; width: 20; height: 2; radius: 1; rotation: -40; color: tb.on ? Theme.t.onAccent : Theme.t.icon }
        Rectangle { visible: tb.hovered; z: 9; color: Theme.t.tooltip_bg; border.width: 1; border.color: Theme.t.menu_border; radius: 6
            width: tipL.width + 14; height: 24; anchors { left: parent.right; leftMargin: 10; verticalCenter: parent.verticalCenter }
            Label { id: tipL; anchors.centerIn: parent; font.pixelSize: 11; text: tb.tip + "  " + (Backend.toolKeys[tb.tool] || "") } } }

    // a little picture of an easing curve
    component EaseIcon: Canvas {
        id: ei
        property string how: "linear"
        property var curve: null
        property color ink: Theme.t.text
        width: 34; height: 26
        onHowChanged: requestPaint()
        onCurveChanged: requestPaint()
        onPaint: { var c = getContext("2d"); c.reset(); c.strokeStyle = ink; c.lineWidth = 1.6; c.beginPath()
            for (var i = 0; i <= 30; i++) { var t = i / 30, v = win.easeVal(t, how, curve); var x = 3 + t * (width - 6), y = height - 5 - v * (height - 10)
                if (i === 0) c.moveTo(x, y); else c.lineTo(x, y) }
            c.stroke() } }

    islands: [
        // tools, down the left
        Rectangle { id: toolsIsland; objectName: "tools"; visible: !Backend.showStart; x: 12; y: 64; width: toolCol.width + 8; height: toolCol.height + 8; radius: 16
            color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
            Grid { id: toolCol; x: 4; y: 4; spacing: 1; columns: win.toolCols
                Tool { tool: "select"; icon: "select"; tip: "Choose and move" }
                Tool { tool: "brush"; icon: "brush"; tip: "Brush" }
                Tool { tool: "bucket"; icon: "bucket"; tip: "Paint bucket: colour in" }
                Tool { tool: "pen"; icon: "pen"; tip: "Pen: curves" }
                Tool { tool: "rect"; tip: "Rectangle" }
                Tool { tool: "ellipse"; tip: "Ellipse" }
                Tool { tool: "line"; tip: "Line" }
                Tool { tool: "text"; icon: "type"; tip: "Words" }
                Tool { tool: "eraser"; icon: "eraser"; tip: "Eraser" }
                Tool { tool: "picker"; icon: "picker"; tip: "Eyedropper" }
                Rectangle { visible: win.toolCols === 1; width: 40; height: 1; color: Theme.t.islandLine }
                Tool { tool: "path"; icon: "route"; tip: "Motion path" }
                Tool { tool: "camera"; icon: "camera"; tip: "Camera" }
                Tool { tool: "hand"; icon: "hand"; tip: "Look around" }
                Rectangle { visible: win.toolCols === 1; width: 40; height: 1; color: Theme.t.islandLine }
                // fill and line: click to choose; the ring's thickness is the line's width
                Item { objectName: "fillSwatch"; width: 40; height: 34
                    Rectangle { anchors.centerIn: parent; width: 24; height: 24; radius: 7; color: Backend.fill || "transparent"; border.width: 1; border.color: Theme.t.islandLine
                        Rectangle { visible: Backend.fill === ""; anchors.centerIn: parent; width: 30; height: 2; rotation: -45; color: Theme.t.danger } }
                    MouseArea { anchors.fill: parent; onClicked: win.colourFor = win.colourFor === "fill" ? "" : "fill" } }
                Item { objectName: "strokeSwatch"; width: 40; height: 34
                    Rectangle { anchors.centerIn: parent; width: 30; height: 30; radius: 9; color: "#E9ECF0" }
                    Rectangle { anchors.centerIn: parent; width: 22; height: 22; radius: 11; color: "transparent"; border.width: Math.max(2, Math.min(7, Backend.strokeWidth / 2)); border.color: Backend.stroke || "#B0B6BE" }
                    MouseArea { anchors.fill: parent; onClicked: win.colourFor = win.colourFor === "stroke" ? "" : "stroke" } } } },
        // the show: playing, onion skin; Make It Move; the library; export; the file
        Island { objectName: "showIsland"; visible: !Backend.showStart; anchors { right: parent.right; rightMargin: win.liftRight } y: win.topY
            Seg { objectName: "playBtn"; icon: Backend.playing ? "pause" : "play"; tip: (Backend.playing ? "Stop" : "Play") + "  Enter"; onClicked: Backend.togglePlay() }
            Seg { icon: "repeat"; tip: "Loop"; on: Backend.loop; onClicked: Backend.setLoop(!Backend.loop) }
            Seg { objectName: "onionBtn"; icon: "layers"; text: "Onion Skin"; on: Backend.onion; tip: "The drawings before (blue) and after (orange), faintly"; onClicked: Backend.setOnion(!Backend.onion) }
            Seg { icon: "undo"; tip: "Undo  Ctrl+Z"; onClicked: Backend.undo() }
            Seg { icon: "redo"; tip: "Redo  Ctrl+Shift+Z"; onClicked: Backend.redo() }
            Seg { objectName: "moveBtn"; icon: "wand"; text: "Make It Move"; primary: true; tip: "A ready-made motion for what's chosen"; onClicked: { win.showMove = !win.showMove; win.showEase = false } }
            Seg { objectName: "libBtn"; icon: "stamp"; text: "Symbols"; on: win.showLib; tip: "Drawings with timelines of their own  F8 makes one"; onClicked: win.showLib = !win.showLib }
            Seg { objectName: "exportBtn"; icon: "upload"; text: Backend.exporting >= 0 ? Math.round(Backend.exporting * 100) + "%" : "Export"
                tip: Backend.exporting >= 0 ? "Making the export" : ""
                onClicked: if (Backend.exporting < 0) win.menu = { x: win.width - 290, y: 56, kind: "export" } }
            Seg { visible: Backend.exporting >= 0; icon: "x"; tip: "Stop the export"; onClicked: Backend.cancelExport() }
            Seg { objectName: "fileBtn"; icon: "dots"; tip: "File"; onClicked: win.menu = { x: win.width - 240, y: 56, kind: "file" } } },
        // inside a symbol: where you are, and the way back
        Island { objectName: "symbolBar"; visible: !!Backend.editing.sym && !Backend.showStart; anchors.horizontalCenter: parent.horizontalCenter; y: win.topY + 52
            Seg { icon: "back"; text: "Scene"; tip: "Back to the scene  Esc"; onClicked: Backend.leaveSymbol() }
            Label { text: "Inside “" + (Backend.editing.name || "") + "”"; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter; leftPadding: 4; rightPadding: 10 } },
        Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: timeline.height + 96 } }
    ]

    // ---------------------------------------------------------------- the stage
    AnimStage { id: stage; objectName: "stage"; x: win.toolsRight; y: 0; width: parent.width - x; height: timeline.y - 8; backend: Backend
        onTextWanted: function (vx, vy, sx, sy) { win.textX = vx + stage.x; win.textY = vy + stage.y; win.textSX = sx; win.textSY = sy; win.typing = true; words.text = ""; words.input.forceActiveFocus() } }
    TextBox { id: words; objectName: "words"; visible: win.typing; z: 30; x: Math.min(win.textX, parent.width - width - 10); y: win.textY - height / 2; width: 320; height: 34
        placeholder: "Type, then Enter"
        onAccepted: { var t = text; win.typing = false; if (win.rewording) Backend.setChosenText("text", t); else Backend.addText(win.textSX, win.textSY, t, win.textSize); win.rewording = false }
        Keys.onEscapePressed: { win.typing = false; win.rewording = false } }

    // the view: zoom, fit, see through the camera
    Island { objectName: "viewIsland"; z: 5; anchors { right: parent.right; rightMargin: 12 } y: timeline.y - height - 12
        Seg { icon: "zoomout"; tip: "Zoom out  Ctrl+−"; onClicked: stage.zoomOut() }
        Seg { text: Math.round(stage.zoom * 100) + "%"; tip: "Fit the stage  Ctrl+0"; onClicked: stage.fitView() }
        Seg { icon: "zoom"; tip: "Zoom in  Ctrl+="; onClicked: stage.zoomIn() }
        Seg { visible: Backend.hasCamera && !Backend.editing.sym; icon: "camera"; text: "Camera View"; on: Backend.camView; tip: "See it as it'll be exported"; onClicked: Backend.setCamView(!Backend.camView) } }

    // ---------------------------------------------------------------- the tool's options, and what it does
    Column { id: optionsArea; z: 5; x: win.toolsRight + 12; width: parent.width - x - 280; y: timeline.y - height - 10; spacing: 6
        // (shown by what's in hand, never by its own width: hidden, its buttons count as hidden too, and it would never come back)
        Island { id: opts; objectName: "toolOptions"
            visible: ["brush", "pen", "line", "rect", "ellipse", "bucket", "camera"].indexOf(Backend.tool) >= 0 || (Backend.tool === "select" && win.chosen.count > 0)
                     || (Backend.tool === "path" && win.here.hasPath === true)
            Row { id: optRow; spacing: 4
                // the brush
                Label { visible: Backend.tool === "brush" || Backend.tool === "pen" || Backend.tool === "line" || Backend.tool === "rect" || Backend.tool === "ellipse"; text: "Size"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; leftPadding: 6 }
                Repeater { model: (Backend.tool === "brush" || Backend.tool === "pen" || Backend.tool === "line" || Backend.tool === "rect" || Backend.tool === "ellipse") ? [2, 4, 6, 10, 16, 28] : []
                    Seg { required property int modelData; text: modelData; on: Math.round(Backend.strokeWidth) === modelData; onClicked: Backend.setStrokeWidth(modelData) } }
                Label { visible: Backend.tool === "brush"; text: "Smoothing"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; leftPadding: 8 }
                Seg { visible: Backend.tool === "brush"; text: "−"; onClicked: Backend.setSmoothing(Backend.smoothing - 1) }
                Label { visible: Backend.tool === "brush"; objectName: "smoothingValue"; text: Backend.smoothing; width: 18; horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter }
                Seg { visible: Backend.tool === "brush"; text: "+"; onClicked: Backend.setSmoothing(Backend.smoothing + 1) }
                Seg { visible: Backend.tool === "brush"; text: "Taper"; on: Backend.taper; tip: "Thin at both ends, like a brush lifted (a pen tablet's pressure does this itself)"; onClicked: Backend.setTaper(!Backend.taper) }
                // the bucket
                Label { visible: Backend.tool === "bucket"; text: "Close gaps"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; leftPadding: 6 }
                Repeater { model: Backend.tool === "bucket" ? [["none", "None"], ["small", "Small"], ["medium", "Medium"], ["large", "Large"]] : []
                    Seg { required property var modelData; objectName: "gap-" + modelData[0]; text: modelData[1]; on: Backend.gap === modelData[0]; onClicked: Backend.setGap(modelData[0]) } }
                // text: its size, for new text and for a chosen one; and a chosen text's words, typed again in place
                Label { visible: Backend.tool === "text" || (Backend.tool === "select" && win.chosen.kind === "text"); text: "Size"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; leftPadding: 6 }
                Repeater { model: Backend.tool === "text" || (Backend.tool === "select" && win.chosen.kind === "text") ? [24, 48, 72, 120, 200] : []
                    Seg { required property var modelData; text: String(modelData); on: (win.chosen.kind === "text" && Backend.tool === "select" ? win.chosen.size : win.textSize) === modelData
                        onClicked: { win.textSize = modelData; if (Backend.tool === "select" && win.chosen.kind === "text") Backend.setChosenText("size", modelData) } } }
                Seg { visible: Backend.tool === "select" && win.chosen.kind === "text"; text: "Edit Words"; tip: "Type its words again"
                    onClicked: { win.rewording = true; win.textX = stage.x + stage.width / 2 - 160; win.textY = stage.y + 60; win.typing = true; words.text = win.chosen.text || ""; words.input.forceActiveFocus() } }
                Seg { visible: Backend.tool === "bucket"; text: "Lines on Every Layer"; on: Backend.fillAll; tip: "Off: only this layer's lines close a space"; onClicked: Backend.setFillAll(!Backend.fillAll) }
                // what's chosen
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0; icon: "flip"; text: "Flip ↔"; tip: "Mirror it side to side"; onClicked: Backend.flip("h") }
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0; text: "Flip ↕"; tip: "Upside down"; onClicked: Backend.flip("v") }
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0; text: "Front"; onClicked: Backend.arrange("front") }
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0; text: "Back"; onClicked: Backend.arrange("back") }
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0; text: "Fade"; tip: "See-through: 100%, 75%, 50%, 25%"
                    onClicked: { var o = win.chosen.opacity === undefined ? 1 : win.chosen.opacity; Backend.setChosenOpacity(o > 0.8 ? 0.75 : o > 0.6 ? 0.5 : o > 0.3 ? 0.25 : 1) } }
                Seg { visible: Backend.tool === "select" && win.chosen.count > 0 && win.chosen.kind !== "symbol"; objectName: "makeSymbol"; icon: "stamp"; text: "Make Symbol"; tip: "F8"; onClicked: Backend.makeSymbol() }
                Repeater { model: Backend.tool === "select" && win.chosen.kind === "symbol" ? [["loop", "Loop"], ["once", "Once"], ["still", "Still"]] : []
                    Seg { required property var modelData; text: modelData[1]; on: win.chosen.play === modelData[0]; onClicked: Backend.setInstance("play", modelData[0]) } }
                Seg { visible: Backend.tool === "select" && win.chosen.kind === "symbol"; text: "−"; tip: "Start on an earlier frame of its own"; onClicked: Backend.setInstance("first", Math.max(0, win.chosen.first - 1)) }
                Label { visible: Backend.tool === "select" && win.chosen.kind === "symbol"; text: "from " + ((win.chosen.first || 0) + 1); font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                Seg { visible: Backend.tool === "select" && win.chosen.kind === "symbol"; text: "+"; onClicked: Backend.setInstance("first", Math.min((win.chosen.symLength || 1) - 1, win.chosen.first + 1)) }
                Seg { visible: Backend.tool === "select" && win.chosen.kind === "symbol"; icon: "edit"; text: "Edit Inside"; onClicked: Backend.editSymbol(win.chosen.sym) }
                Seg { visible: Backend.tool === "select" && win.chosen.kind === "symbol" && !Backend.editing.sym; objectName: "lipBtn"; icon: "smile"; text: "Lip Sync…"
                    tip: "Change this mouth in time with a line of dialogue"; onClicked: win.showLip = true }
                // the camera
                Seg { visible: Backend.tool === "camera"; icon: "zoomout"; tip: "Camera out (shows more)"; onClicked: Backend.setCam("zoom", Backend.camZoom / 1.15) }
                Label { visible: Backend.tool === "camera"; text: Math.round(Backend.camZoom * 100) + "%"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter; width: 44; horizontalAlignment: Text.AlignHCenter }
                Seg { visible: Backend.tool === "camera"; icon: "zoom"; tip: "Camera in (closer)"; onClicked: Backend.setCam("zoom", Backend.camZoom * 1.15) }
                Seg { visible: Backend.tool === "camera"; text: "Reset"; tip: "The whole stage, straight"; onClicked: Backend.setCam("reset", 0) }
                // a motion path
                Seg { visible: Backend.tool === "path" && win.here.hasPath === true; text: "Turn Along Path"; on: win.here.orient === true; onClicked: Backend.setOrient(!win.here.orient) }
                Seg { visible: Backend.tool === "path" && win.here.hasPath === true; icon: "trash"; text: "Clear Path"; onClicked: Backend.clearPath() } } }
        Label { objectName: "hint"; width: parent.width; text: Backend.hint; font.pixelSize: 11; secondary: true; elide: Text.ElideRight; leftPadding: 4 } }

    // ---------------------------------------------------------------- the timeline
    Rectangle { id: timeline; objectName: "timeline"; x: 0; width: parent.width; height: 262; y: parent.height - height; color: Theme.t.island; radius: 0
        border.width: 1; border.color: Theme.t.islandLine
        // sideways through a long animation: the wheel sideways (or Shift and the wheel), and the bar under the frames;
        // while it plays, or when the frame jumps out of sight, the frames follow the playhead
        function showFrame(f) {
            var x = f * win.cw, w = frames.width
            if (x < frames.contentX || x + win.cw > frames.contentX + w)
                frames.contentX = Math.max(0, Math.min(frames.contentWidth - w, Backend.playing ? x - win.cw * 2 : x - w / 2))
        }
        Connections { target: Backend; function onMoved() { timeline.showFrame(Backend.frame) } }
        WheelHandler { acceptedModifiers: Qt.ShiftModifier; orientation: Qt.Vertical
            onWheel: function (e) { frames.contentX = Math.max(0, Math.min(frames.contentWidth - frames.width, frames.contentX - e.angleDelta.y)) } }
        WheelHandler { acceptedModifiers: Qt.NoModifier; orientation: Qt.Horizontal
            onWheel: function (e) { frames.contentX = Math.max(0, Math.min(frames.contentWidth - frames.width, frames.contentX - e.angleDelta.x)) } }
        Rectangle { objectName: "timelineBar"; visible: frames.contentWidth > frames.width + 1; x: win.names; y: parent.height - 40 - 7; z: 5; width: frames.width; height: 6; radius: 3
            color: Theme.t.dark ? "#1AFFFFFF" : "#14000000"
            Rectangle { x: frames.contentX / frames.contentWidth * parent.width; width: Math.max(24, frames.width / frames.contentWidth * parent.width); height: parent.height; radius: 3
                color: Theme.t.text_secondary; opacity: 0.6 }
            MouseArea { anchors.fill: parent; anchors.margins: -6
                function at(mx) { frames.contentX = Math.max(0, Math.min(frames.contentWidth - frames.width, mx / parent.width * frames.contentWidth - frames.width / 2)) }
                onPressed: function (m) { at(m.x) } onPositionChanged: function (m) { at(m.x) } } }
        // layer buttons
        Row { x: 8; y: 6; spacing: 2; height: 26
            Seg { objectName: "addLayer"; icon: "plus"; tip: "New layer"; onClicked: Backend.addLayer() }
            Seg { icon: "folder"; tip: "New folder, with this layer in it"; onClicked: Backend.addFolder() }
            Seg { icon: "music"; tip: "Add a sound (starts here)"; onClicked: win.addSound() }
            Seg { visible: !Backend.editing.sym; icon: "camera"; tip: "Camera"; onClicked: Backend.addCamera() }
            Seg { icon: "up"; tip: "Layer up"; onClicked: Backend.nudgeLayer(-1) }
            Seg { icon: "down"; tip: "Layer down"; onClicked: Backend.nudgeLayer(1) }
            Seg { icon: "trash"; tip: "Delete layer"; onClicked: Backend.deleteLayer() } }
        // this frame: its keyframe's label, tween and easing
        Row { objectName: "keyBar"; x: win.names + 8; y: 6; spacing: 4; height: 26
            Label { text: "Frame " + (Backend.frame + 1) + " of " + Backend.length; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; rightPadding: 6; width: 104 }
            TextBox { id: labelBox; objectName: "labelBox"; width: 150; height: 26; placeholder: "Label this frame…"; visible: win.here.kind === "art" || win.here.kind === "camera"
                onAccepted: { Backend.setLabel(text); input.focus = false } }
            Item { width: 6; height: 1 }
            Repeater { model: (win.here.kind === "art" || win.here.kind === "camera") && win.here.canTween ? (win.here.kind === "camera" ? [["", "Hold"], ["motion", "Move"]] : [["", "Hold"], ["motion", "Move"], ["shape", "Morph"]]) : []
                Seg { required property var modelData; objectName: "tween-" + (modelData[0] || "none"); text: modelData[1]; on: (win.here.tween || "") === modelData[0]
                    tip: modelData[0] === "motion" ? "What's in both keyframes moves between them" : modelData[0] === "shape" ? "Each drawing becomes the next one's" : "No tween: it changes all at once"
                    onClicked: Backend.setTweenKind(modelData[0]) } }
            Pressable { objectName: "easeBtn"; visible: !!win.here.tween; width: easeRow.width + 14; height: 26; radius: 8; color: hovered || win.showEase ? Theme.t.hover : "transparent"
                onClicked: { win.showEase = !win.showEase; win.showMove = false }
                Row { id: easeRow; x: 7; spacing: 4; anchors.verticalCenter: parent.verticalCenter
                    EaseIcon { width: 26; height: 20; how: win.here.ease || "linear"; curve: win.here.curve }
                    Label { text: win.easeNames[win.here.ease] || "Steady"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }
            Seg { visible: win.here.hasPath === true; icon: "route"; text: "On a Path"; tip: "Pick the motion path tool to change it"; onClicked: Backend.setTool("path") }
            Seg { visible: (win.here.kind === "art") && !win.here.canTween && !Backend.playing && !win.here.empty; icon: "wand"; text: "Make It Move…"
                tip: "A ready-made motion; or go further along, change the drawing there (F6), and come back for a tween"; onClicked: win.showMove = true } }
        // the layers' names, with show, lock, and what kind each is
        Flickable { id: rows; x: 0; y: 58; width: parent.width; height: parent.height - 58 - 40; contentHeight: rowCol.height + 10; clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column { id: rowCol; width: parent.width
                Repeater { model: Backend.layers
                    Item { id: lrow; required property var modelData; required property int index; width: rows.width; height: modelData.shown ? win.rowH : 0; visible: modelData.shown
                        readonly property var rng: Backend.frameRange
                        Rectangle { anchors.fill: parent; color: lrow.modelData.current ? Qt.alpha(Theme.t.accent, 0.12) : "transparent" }
                        Pressable { objectName: "layer-" + lrow.index; width: win.names; height: parent.height; radius: 0; opacity: lrow.modelData.dim ? 0.55 : 1
                            onClicked: Backend.pickLayer(lrow.index)
                            // from the keyboard: Tab to a layer, Return picks it, the Menu key (or Shift+F10) opens its menu
                            Accessible.description: lrow.modelData.kind + " layer" + (lrow.modelData.current ? ", the one being drawn on" : "")
                                                    + (lrow.modelData.visible === false ? ", hidden" : "") + (lrow.modelData.locked ? ", locked" : "")
                            onMenuAsked: { Backend.pickLayer(lrow.index); var q = mapToItem(win.contentItem, width / 2, height / 2); win.menu = { x: q.x, y: q.y, kind: "layer", i: lrow.index } }
                            onDoubleClicked: { win.renaming = lrow.index; renameBox.text = lrow.modelData.name; renameBox.input.forceActiveFocus(); renameBox.input.selectAll() }
                            MouseArea { anchors.fill: parent; acceptedButtons: Qt.RightButton
                                onClicked: function (m) { Backend.pickLayer(lrow.index); var q = mapToItem(win.contentItem, m.x, m.y); win.menu = { x: q.x, y: q.y, kind: "layer", i: lrow.index } } }
                            Row { x: 6 + lrow.modelData.depth * 14; anchors.verticalCenter: parent.verticalCenter; spacing: 2
                                Pressable { width: 22; height: 22; radius: 6; visible: lrow.modelData.kind === "folder"; onClicked: Backend.setLayer(lrow.index, "open", !lrow.modelData.open)
                                    Glyph { anchors.centerIn: parent; name: lrow.modelData.open ? "folderopen" : "folder"; size: 13; ink: Theme.t.accent } }
                                Glyph { visible: lrow.modelData.kind === "sound" || lrow.modelData.kind === "camera"; width: 22; height: 22; name: lrow.modelData.kind === "sound" ? "music" : "camera"; size: 13
                                    ink: lrow.modelData.kind === "camera" ? Theme.t.danger : Theme.t.accent }
                                Pressable { width: 22; height: 22; radius: 6; onClicked: Backend.setLayer(lrow.index, "visible", !lrow.modelData.visible)
                                    Glyph { anchors.centerIn: parent; name: lrow.modelData.visible ? "eye" : "eyeoff"; size: 13 } }
                                Pressable { width: 22; height: 22; radius: 6; visible: lrow.modelData.kind !== "sound"; onClicked: Backend.setLayer(lrow.index, "locked", !lrow.modelData.locked)
                                    Glyph { anchors.centerIn: parent; name: lrow.modelData.locked ? "lock" : "unlock"; size: 13; ink: lrow.modelData.locked ? Theme.t.accent : Theme.t.icon } } }
                            Label { x: 6 + lrow.modelData.depth * 14 + (lrow.modelData.kind === "art" ? 52 : 74); width: parent.width - x - 34; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight
                                text: lrow.modelData.name; font.weight: lrow.modelData.current ? Font.DemiBold : Font.Normal; font.pixelSize: 12 }
                            Label { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } visible: lrow.modelData.opacity < 0.999
                                text: Math.round(lrow.modelData.opacity * 100) + "%"; font.pixelSize: 10; secondary: true } }
                        // its frames
                        Item { id: fr; x: win.names; width: rows.width - win.names; height: parent.height; clip: true
                            // the chosen run
                            Rectangle { visible: lrow.rng.layer === lrow.index; x: (lrow.rng.from || 0) * win.cw - frames.contentX; width: ((lrow.rng.to || 0) - (lrow.rng.from || 0) + 1) * win.cw
                                y: 1; height: parent.height - 2; radius: 4; color: Qt.alpha(Theme.t.accent, 0.18); border.width: 1; border.color: Theme.t.accent }
                            Repeater { model: lrow.modelData.keys
                                Item { required property var modelData
                                    x: modelData.frame * win.cw - frames.contentX + (win.dragRow === lrow.index && lrow.rng.layer === lrow.index && modelData.frame >= lrow.rng.from && modelData.frame <= lrow.rng.to ? win.dragBy * win.cw : 0)
                                    width: (modelData.end - modelData.frame + 1) * win.cw; height: win.rowH
                                    Rectangle { anchors { fill: parent; topMargin: 4; bottomMargin: 4 } radius: 4
                                        color: parent.modelData.tween === "motion" ? Qt.rgba(0.48, 0.38, 1, 0.28) : parent.modelData.tween === "shape" ? Qt.rgba(0.19, 0.64, 0.42, 0.3)
                                               : (parent.modelData.empty ? "transparent" : Qt.rgba(0.5, 0.55, 0.62, 0.18))
                                        border.width: 1; border.color: Qt.rgba(0.5, 0.55, 0.62, 0.35) }
                                    Rectangle { visible: !!parent.modelData.tween && parent.width > win.cw * 2 && !parent.modelData.label; x: win.cw; y: parent.height / 2; width: parent.width - win.cw * 1.6; height: 1.5
                                        color: parent.modelData.tween === "shape" ? "#30A46C" : "#7B61FF" }
                                    Label { visible: !!parent.modelData.label; x: win.cw + 2; width: Math.max(0, parent.width - win.cw - 6); anchors.verticalCenter: parent.verticalCenter
                                        text: "⚑ " + parent.modelData.label; font.pixelSize: 10; elide: Text.ElideRight; color: Theme.t.accent }
                                    Rectangle { x: win.cw / 2 - 4; y: parent.height / 2 - 4; width: 8; height: 8; radius: lrow.modelData.kind === "camera" ? 1 : 4; rotation: lrow.modelData.kind === "camera" ? 45 : 0
                                        color: parent.modelData.empty ? "transparent" : lrow.modelData.kind === "camera" ? Theme.t.danger : Theme.t.text; border.width: 1.5
                                        border.color: lrow.modelData.kind === "camera" ? Theme.t.danger : Theme.t.text }
                                    Rectangle { visible: parent.modelData.path; x: win.cw / 2 + 5; y: 5; width: 5; height: 5; radius: 2.5; color: "#7B61FF" } } }
                            // a sound: its waveform, from where it starts
                            Canvas { id: wave; visible: lrow.modelData.kind === "sound"; anchors.fill: parent
                                property var peaks: lrow.modelData.peaks || []
                                property int start: lrow.modelData.sound ? lrow.modelData.sound.start : 0
                                property real cx: frames.contentX
                                property real cwNow: win.cw
                                onPeaksChanged: requestPaint(); onStartChanged: requestPaint(); onCxChanged: requestPaint(); onCwNowChanged: requestPaint()
                                onPaint: { var c = getContext("2d"); c.reset(); c.fillStyle = Qt.rgba(0.17, 0.67, 0.93, 0.55)
                                    var mid = height / 2, first = Math.max(0, Math.floor(cx / win.cw) - start), last = Math.min(peaks.length, first + Math.ceil(width / win.cw) + 2)
                                    for (var i = first; i < last; i++) { var x = (start + i) * win.cw - cx, h = Math.max(1, peaks[i] * (height - 8)); c.fillRect(x + 1, mid - h / 2, Math.max(1, win.cw - 2), h) } } }
                            Label { visible: lrow.modelData.kind === "sound" && (lrow.modelData.peaks || []).length === 0; x: (lrow.modelData.sound ? lrow.modelData.sound.start : 0) * win.cw - frames.contentX + 6
                                anchors.verticalCenter: parent.verticalCenter; text: lrow.modelData.sound ? "♪ " + lrow.modelData.sound.file : ""; font.pixelSize: 10; secondary: true }
                            MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton
                                property int startF: 0
                                property int grabF: 0
                                property bool dragRun: false
                                function at(mx) { return Math.max(0, Math.floor((mx + frames.contentX) / win.cw)) }
                                function isKey(f) { var ks = lrow.modelData.keys; for (var i = 0; i < ks.length; i++) if (ks[i].frame === f) return true; return false }
                                onPressed: function (m) {
                                    var f = at(m.x), R = Backend.frameRange
                                    Backend.pickLayer(lrow.index)
                                    if (lrow.modelData.kind === "sound") { Backend.goTo(f); if (m.button === Qt.RightButton) { var q0 = mapToItem(win.contentItem, m.x, m.y); win.menu = { x: q0.x, y: q0.y, kind: "layer", i: lrow.index } } return }
                                    if (m.button === Qt.RightButton) {
                                        if (!(R.layer === lrow.index && f >= R.from && f <= R.to)) Backend.selectFrames(lrow.index, f, f)
                                        Backend.goTo(f); var q = mapToItem(win.contentItem, m.x, m.y); win.menu = { x: q.x, y: q.y, kind: "frames" }; return }
                                    if ((m.modifiers & Qt.ShiftModifier) && R.layer === lrow.index) { Backend.selectFrames(lrow.index, Math.min(R.from, f), Math.max(R.to, f)); return }
                                    if (R.layer === lrow.index && f >= R.from && f <= R.to && R.to > R.from) { dragRun = true; grabF = f; win.dragRow = lrow.index; win.dragBy = 0; return }
                                    if (isKey(f)) { Backend.selectFrames(lrow.index, f, f); Backend.goTo(f); dragRun = true; grabF = f; win.dragRow = lrow.index; win.dragBy = 0; return }
                                    dragRun = false; startF = f; Backend.selectFrames(lrow.index, f, f); Backend.goTo(f) }
                                onPositionChanged: function (m) { if (!pressed) return
                                    var f = at(m.x)
                                    if (dragRun) win.dragBy = Math.max(-Backend.frameRange.from, f - grabF)
                                    else if (lrow.modelData.kind !== "sound") { Backend.selectFrames(lrow.index, startF, f); Backend.goTo(f) } }
                                onReleased: function (m) { if (dragRun) { var by = win.dragBy; dragRun = false; win.dragRow = -1; win.dragBy = 0
                                        if (by !== 0) Backend.moveFrames(by, (m.modifiers & Qt.AltModifier) !== 0) } } } } } } } }
        // the layer being renamed
        TextBox { id: renameBox; objectName: "renameBox"; visible: win.renaming >= 0; z: 3; x: 60; width: win.names - 66; height: 26
            y: rows.y + Math.max(0, win.renaming) * win.rowH - rows.contentY + 2
            onAccepted: { Backend.setLayer(win.renaming, "name", text); win.renaming = -1 }
            Keys.onEscapePressed: win.renaming = -1
            input.onActiveFocusChanged: if (!input.activeFocus && win.renaming >= 0) win.renaming = -1 }
        // the frame numbers and the playhead, over the frames (scrolled sideways together)
        Flickable { id: frames; objectName: "frames"; x: win.names; y: 36; width: parent.width - win.names - 10; height: 20; contentWidth: (Backend.length + 40) * win.cw; clip: true
            boundsBehavior: Flickable.StopAtBounds; flickableDirection: Flickable.HorizontalFlick
            Repeater { model: Math.ceil((Backend.length + 40) / (win.cw < 10 ? 10 : 5))
                Label { required property int index; readonly property int every: win.cw < 10 ? 10 : 5
                    x: index * every * win.cw + 2; y: 2; text: index * every + 1; font.pixelSize: 10; secondary: true } }
            Rectangle { x: Backend.length * win.cw; width: 1; height: parent.height; color: Theme.t.islandLine }
            MouseArea { anchors.fill: parent; onPressed: function (m) { Backend.goTo(Math.floor(m.x / win.cw)) } onPositionChanged: function (m) { if (pressed) Backend.goTo(Math.floor(m.x / win.cw)) }
                onWheel: function (w) { if (w.modifiers & Qt.ControlModifier) win.cw = Math.max(6, Math.min(40, win.cw + (w.angleDelta.y > 0 ? 2 : -2))); else w.accepted = false } } }
        Rectangle { objectName: "playhead"; x: win.names + Backend.frame * win.cw - frames.contentX; y: 36; width: win.cw; height: parent.height - 36 - 40; color: "transparent"
            visible: x >= win.names - 1 && x < timeline.width
            Rectangle { x: parent.width / 2 - 1; y: 14; width: 2; height: parent.height - 14; color: Theme.t.danger }
            Rectangle { width: parent.width; height: 14; radius: 3; color: Theme.t.danger } }
        // under the layers: length, frames a second; frame by frame; onion skin; the timeline's zoom
        Row { objectName: "lengthRow"; x: 8; anchors { bottom: parent.bottom; bottomMargin: 7 } spacing: 3; height: 26
            Label { text: "Length"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; rightPadding: 2 }
            Seg { text: "−"; tip: "Half a second shorter"; onClicked: Backend.setLength(Backend.length - Backend.fps / 2) }
            Label { text: (Backend.length / Backend.fps).toFixed(1) + " s"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter; width: 42; horizontalAlignment: Text.AlignHCenter }
            Seg { text: "+"; tip: "Half a second longer"; onClicked: Backend.setLength(Backend.length + Backend.fps / 2) }
            Seg { text: Backend.fps + " fps"; tip: "Frames each second"; onClicked: { var all = [8, 12, 15, 24, 25, 30, 48, 60]; Backend.setFps(all[(all.indexOf(Backend.fps) + 1) % all.length]) } }
            Rectangle { width: 1; height: 18; color: Theme.t.islandLine; anchors.verticalCenter: parent.verticalCenter }
            Seg { objectName: "newDrawing"; icon: "plus"; text: "New Drawing"; tip: "On " + (Backend.step === 1 ? "a frame" : Backend.step + " frames") + " to an empty drawing, the last one showing faintly  D"; onClicked: Backend.newDrawing() }
            Repeater { model: [[1, "Ones"], [2, "Twos"], [3, "Threes"]]
                Seg { required property var modelData; text: modelData[1]; on: Backend.step === modelData[0]; tip: "Each new drawing lasts " + modelData[0] + " frame" + (modelData[0] > 1 ? "s" : "")
                    onClicked: Backend.setStep(modelData[0]) } }
            Rectangle { width: 1; height: 18; color: Theme.t.islandLine; anchors.verticalCenter: parent.verticalCenter }
            Label { text: "Onion"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
            Seg { text: Backend.onionBefore + " before"; tip: "How many drawings before show (blue)"; onClicked: Backend.setOnionRange((Backend.onionBefore + 1) % 5, Backend.onionAfter) }
            Seg { text: Backend.onionAfter + " after"; tip: "How many drawings after show (orange)"; onClicked: Backend.setOnionRange(Backend.onionBefore, (Backend.onionAfter + 1) % 5) } }
        Row { anchors { right: parent.right; rightMargin: 10; bottom: parent.bottom; bottomMargin: 7 } spacing: 2; height: 26
            Seg { icon: "zoomout"; tip: "Frames narrower"; onClicked: win.cw = Math.max(6, win.cw - 3) }
            Seg { icon: "zoom"; tip: "Frames wider"; onClicked: win.cw = Math.min(40, win.cw + 3) } } }

    // ---------------------------------------------------------------- Make It Move
    Rectangle { objectName: "movePanel"; visible: win.showMove; z: 45; width: 470; height: moveCol.height + 24; radius: 16; x: win.width - width - 14; y: 58
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        Column { id: moveCol; x: 12; y: 12; width: parent.width - 24; spacing: 10
            Row { spacing: 8; Glyph { name: "wand"; size: 16; ink: Theme.t.accent }
                Label { text: "Make It Move"; font.weight: Font.DemiBold; font.pixelSize: 15 } }
            Label { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; secondary: true
                text: win.chosen.count > 0 ? "For what's chosen, starting at the playhead. Change any keyframe it makes to make the motion your own."
                                           : "For everything on “" + ((Backend.layers[Backend.layer] || {}).name || "this layer") + "” here (or choose a drawing first), starting at the playhead." }
            Grid { columns: 2; spacing: 6
                Repeater { model: Backend.presets
                    Pressable { required property var modelData; objectName: "move-" + modelData.id; width: (moveCol.width - 6) / 2; height: 46; radius: 10
                        color: hovered ? Theme.t.hover : Qt.alpha(Theme.t.text, 0.04)
                        onClicked: { win.showMove = false; Backend.makeItMove(modelData.id) }
                        Column { x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                            Label { text: parent.parent.modelData.name; font.pixelSize: 13; font.weight: Font.DemiBold }
                            Label { text: parent.parent.modelData.about; font.pixelSize: 11; secondary: true } } } } } } }
    MouseArea { anchors.fill: parent; z: 44; visible: win.showMove || win.showEase || win.showLip; onClicked: { win.showMove = false; win.showEase = false; win.showLip = false } }

    // ---------------------------------------------------------------- lip sync
    Rectangle { objectName: "lipPanel"; visible: win.showLip; z: 45; width: 520; height: Math.min(win.height - 80, lipCol.height + 24); radius: 16
        x: win.width - width - 14; y: 58; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border; clip: true
        MouseArea { anchors.fill: parent }
        Flickable { anchors { fill: parent; margins: 12 } contentHeight: lipCol.height; boundsBehavior: Flickable.StopAtBounds
            Column { id: lipCol; width: parent.width; spacing: 10
                Row { spacing: 8; Glyph { name: "smile"; size: 16; ink: Theme.t.accent }
                    Label { text: "Lip Sync"; font.weight: Font.DemiBold; font.pixelSize: 15 } }
                Label { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; secondary: true
                    text: "Flipbook listens to the line and changes the mouth to match, frame by frame, from where the sound starts. It works in any language." }
                Label { visible: win.lipInfo.inSymbol === true; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; color: Theme.t.danger
                    text: "Lip sync works on the scene's timeline: go back to the scene first." }
                // the line
                Label { text: "The line"; font.pixelSize: 12; font.weight: Font.DemiBold }
                Flow { width: parent.width; spacing: 4
                    Repeater { model: win.lipInfo.sounds || []
                        Seg { required property var modelData; objectName: "lipSound-" + modelData.id; icon: "music"; text: modelData.name; on: win.lipInfo.sound === modelData.id
                            tip: "Starts at frame " + (modelData.start + 1); onClicked: Backend.setLipSound(modelData.id) } }
                    Seg { visible: (win.lipInfo.sounds || []).length === 0; icon: "plus"; text: "Add the Line as a Sound…"; onClicked: win.addSound() } }
                // the mouth
                Label { text: "The mouth"; font.pixelSize: 12; font.weight: Font.DemiBold }
                Label { visible: !!win.lipInfo.mouth.sym; width: parent.width; font.pixelSize: 12
                    text: "“" + (win.lipInfo.mouth.name || "") + "”: " + (win.lipInfo.mouth.drawings || 0) + " drawings" }
                Label { visible: !win.lipInfo.mouth.sym; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; secondary: true
                    text: "Choose the mouth on the stage: a symbol with a mouth drawing on each frame (label them Rest, M B P, Ee, Eh, Ah, Oh, Oo, F V, or Closed, Half, Open). Or start with a ready-made set:" }
                Flow { width: parent.width; spacing: 4
                    Seg { objectName: "makeCartoonMouths"; icon: "smile"; text: "Make Cartoon Mouths"; tip: "Eight shapes"; onClicked: Backend.makeMouths("cartoon") }
                    Seg { objectName: "makeAnimeMouths"; icon: "smile"; text: "Make Anime Mouths"; tip: "Closed, half and open flaps"; onClicked: Backend.makeMouths("anime") } }
                // which drawing is which
                Row { visible: !!win.lipInfo.mouth.sym; spacing: 4
                    Label { text: "Style"; font.pixelSize: 12; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter; rightPadding: 6 }
                    Seg { objectName: "lipCartoon"; text: "Cartoon"; on: win.lipInfo.style === "cartoon"; tip: "Eight mouth shapes, from the vowels and consonants"; onClicked: Backend.setLipStyle("cartoon") }
                    Seg { objectName: "lipAnime"; text: "Anime Flaps"; on: win.lipInfo.style === "anime"; tip: "Closed, half and open, from how loud it is"; onClicked: Backend.setLipStyle("anime") } }
                Grid { visible: !!win.lipInfo.mouth.sym; columns: 2; spacing: 6
                    Repeater { model: win.lipInfo.map || []
                        Rectangle { required property var modelData; objectName: "lipShape-" + modelData.shape; width: (lipCol.width - 6) / 2; height: 62; radius: 10; color: Qt.alpha(Theme.t.text, 0.05)
                            Rectangle { x: 6; y: 6; width: 50; height: 50; radius: 8; color: "white"
                                Image { anchors.fill: parent; anchors.margins: 2; source: parent.parent.modelData.pic; fillMode: Image.PreserveAspectFit; smooth: true } }
                            Column { x: 64; y: 7; width: parent.width - 64 - 66; spacing: 1
                                Label { text: parent.parent.modelData.name; font.pixelSize: 13; font.weight: Font.DemiBold }
                                Label { width: parent.width; text: parent.parent.modelData.says; font.pixelSize: 10; secondary: true; elide: Text.ElideRight }
                                Label { width: parent.width; text: "frame " + (parent.parent.modelData.frame + 1) + (parent.parent.modelData.label ? " · " + parent.parent.modelData.label : "")
                                    font.pixelSize: 10; secondary: true; elide: Text.ElideRight } }
                            Row { anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter } spacing: 0
                                Seg { text: "‹"; tip: "The drawing before"; onClicked: Backend.stepLipFrame(parent.parent.modelData.shape, -1) }
                                Seg { text: "›"; tip: "The drawing after"; onClicked: Backend.stepLipFrame(parent.parent.modelData.shape, 1) } } } } }
                Row { spacing: 8
                    Seg { objectName: "lipGo"; primary: true; enabled: win.lipInfo.ready === true; icon: "smile"; text: win.lipInfo.busy ? "Listening…" : "Lip Sync"
                        onClicked: { Backend.lipSync() } }
                    Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; secondary: true; width: lipCol.width - 140; wrapMode: Text.Wrap
                        text: "It writes keyframes on the mouth's own layer; change any of them after." } } } } }

    // ---------------------------------------------------------------- easing
    Rectangle { objectName: "easePanel"; visible: win.showEase; z: 45; width: 440; height: easeCol.height + 24; radius: 16; x: win.names + 120; y: timeline.y - height - 8
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        property var curve: win.here.curve || [0.25, 0.1, 0.25, 1]
        Column { id: easeCol; x: 12; y: 12; width: parent.width - 24; spacing: 8
            Label { text: "How it moves between the keyframes"; font.weight: Font.DemiBold }
            Grid { columns: 3; spacing: 6
                Repeater { model: Backend.eases
                    Pressable { required property string modelData; objectName: "ease-" + modelData; width: (easeCol.width - 12) / 3; height: 58; radius: 10
                        color: win.here.ease === modelData ? Qt.alpha(Theme.t.accent, 0.22) : hovered ? Theme.t.hover : Qt.alpha(Theme.t.text, 0.04)
                        onClicked: Backend.setEase(modelData)
                        Column { anchors.centerIn: parent; spacing: 2
                            EaseIcon { anchors.horizontalCenter: parent.horizontalCenter; how: parent.parent.modelData; curve: win.here.curve }
                            Label { anchors.horizontalCenter: parent.horizontalCenter; text: win.easeNames[parent.parent.modelData]; font.pixelSize: 11 } } } } }
            Label { width: parent.width; text: win.easeAbout[win.here.ease] || ""; font.pixelSize: 11; secondary: true }
            // your own: drag the two handles
            Item { visible: win.here.ease === "custom"; width: parent.width; height: 170
                Rectangle { id: graph; objectName: "curveEditor"; x: (parent.width - width) / 2; width: 220; height: 150; radius: 8; color: Qt.alpha(Theme.t.text, 0.05)
                    property var c: win.here.curve || [0.25, 0.1, 0.25, 1]
                    readonly property real pad: 20
                    function px(x) { return pad + x * (width - 2 * pad) }
                    function py(y) { return height - pad - y * (height - 2 * pad) * 0.7 - (height - 2 * pad) * 0.15 }
                    Canvas { id: curveArt; anchors.fill: parent
                        onPaint: { var g = getContext("2d"); g.reset(); var c = graph.c
                            g.strokeStyle = Qt.alpha(Theme.t.text, 0.3); g.lineWidth = 1; g.beginPath(); g.moveTo(graph.px(0), graph.py(0)); g.lineTo(graph.px(c[0]), graph.py(c[1])); g.moveTo(graph.px(1), graph.py(1)); g.lineTo(graph.px(c[2]), graph.py(c[3])); g.stroke()
                            g.strokeStyle = Theme.t.accent; g.lineWidth = 2.4; g.beginPath(); g.moveTo(graph.px(0), graph.py(0)); g.bezierCurveTo(graph.px(c[0]), graph.py(c[1]), graph.px(c[2]), graph.py(c[3]), graph.px(1), graph.py(1)); g.stroke() } }
                    onCChanged: curveArt.requestPaint()
                    Repeater { model: 2
                        Rectangle { required property int index; width: 14; height: 14; radius: 7; color: Theme.t.accent; border.width: 2; border.color: "white"
                            x: graph.px(graph.c[index * 2]) - 7; y: graph.py(graph.c[index * 2 + 1]) - 7
                            MouseArea { anchors.fill: parent; anchors.margins: -6; preventStealing: true
                                onPositionChanged: function (m) { if (!pressed) return
                                    var q = mapToItem(graph, m.x, m.y), c = graph.c.slice()
                                    c[index * 2] = Math.max(0, Math.min(1, (q.x - graph.pad) / (graph.width - 2 * graph.pad)))
                                    c[index * 2 + 1] = Math.max(-1, Math.min(2, ((graph.height - graph.pad - q.y) - (graph.height - 2 * graph.pad) * 0.15) / ((graph.height - 2 * graph.pad) * 0.7)))
                                    graph.c = c }
                                onReleased: Backend.setCurve(graph.c[0], graph.c[1], graph.c[2], graph.c[3]) } } } } } } }

    // ---------------------------------------------------------------- the library of symbols
    Rectangle { objectName: "library"; visible: win.showLib; z: 20; width: 270; x: win.width - width - 12; y: 58; height: Math.min(timeline.y - 120, libCol.height + 24); radius: 16
        color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine; clip: true
        Flickable { anchors { fill: parent; margins: 12 } contentHeight: libCol.height; boundsBehavior: Flickable.StopAtBounds
            Column { id: libCol; width: parent.width; spacing: 8
                Label { text: "Symbols"; font.weight: Font.DemiBold; font.pixelSize: 15 }
                Label { width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 11; secondary: true
                    text: "A symbol is a drawing with a timeline of its own (a blink, a walk cycle, a flickering flame), placed as often as you like. Change it once, and every one changes." }
                Row { Seg { objectName: "libMake"; icon: "stamp"; text: "Make From What's Chosen  F8"; onClicked: Backend.makeSymbol() } }
                Repeater { model: Backend.symbols
                    Rectangle { id: symRow; required property var modelData; objectName: "sym-" + modelData.id; width: libCol.width; height: 66; radius: 10; color: Qt.alpha(Theme.t.text, 0.05)
                        Rectangle { x: 6; y: 6; width: 54; height: 54; radius: 8; color: Qt.alpha(Theme.t.text, 0.06)
                            Image { anchors.fill: parent; anchors.margins: 3; source: symRow.modelData.pic; fillMode: Image.PreserveAspectFit; smooth: true } }
                        Column { x: 68; y: 8; width: parent.width - 68 - 8; spacing: 2
                            Label { text: symRow.modelData.name; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideRight; width: parent.width }
                            Label { text: symRow.modelData.length + " frame" + (symRow.modelData.length === 1 ? "" : "s") + " · used " + symRow.modelData.uses + "×"; font.pixelSize: 10; secondary: true }
                            Row { spacing: 2
                                Seg { icon: "plus"; tip: "Place one on the stage"; onClicked: Backend.placeSymbol(symRow.modelData.id) }
                                Seg { icon: "edit"; tip: "Go inside (its own timeline)"; onClicked: Backend.editSymbol(symRow.modelData.id) }
                                Seg { icon: "copy"; tip: "Duplicate"; onClicked: Backend.duplicateSymbol(symRow.modelData.id) }
                                Seg { icon: "type"; tip: "Rename"; onClicked: { win.symRenaming = symRow.modelData.id; symName.text = symRow.modelData.name; symName.input.forceActiveFocus() } }
                                Seg { icon: "trash"; danger: true; tip: "Delete (and every one placed)"; onClicked: Backend.deleteSymbol(symRow.modelData.id) } } }
                        TextBox { id: symName; visible: win.symRenaming === symRow.modelData.id; x: 66; y: 6; width: parent.width - 72; height: 28
                            onAccepted: { Backend.renameSymbol(symRow.modelData.id, text); win.symRenaming = "" }
                            Keys.onEscapePressed: win.symRenaming = "" } } }
                Label { visible: Backend.symbols.length === 0; width: parent.width; wrapMode: Text.Wrap; font.pixelSize: 12; secondary: true
                    text: "None yet. Choose a drawing on the stage and press F8." } } } }

    // ---------------------------------------------------------------- colours
    Rectangle { objectName: "colours"; visible: win.colourFor !== ""; z: 40; x: win.toolsRight; y: Math.max(64, Math.min(380, win.height - height - 12)); width: 300; height: colCol.height + 20; radius: 14
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        Column { id: colCol; x: 10; y: 10; width: parent.width - 20; spacing: 8
            Label { text: win.colourFor === "fill" ? "Fill" : win.colourFor === "stroke" ? "Line" : "Background"; font.weight: Font.DemiBold }
            // what's chosen on the stage takes it once it's settled: one step of Undo
            ColourPanel { id: colourPanel; width: parent.width; colours: Backend.colours; own: win.swatches; canBeNone: win.colourFor !== "bg"
                current: win.colourFor === "fill" ? Backend.fill : win.colourFor === "stroke" ? Backend.stroke : win.colourFor === "bg" ? Backend.background : ""
                subject: win.colourFor + " " + Backend.selection.join(" ")
                onSettled: function (c) { if (win.colourFor === "bg") Backend.setBackground(c); else if (win.colourFor !== "") Backend.setColour(win.colourFor, c) } }
            Row { visible: win.colourFor !== "bg"
                Seg { icon: "picker"; text: "From the Stage"; tip: "Take a colour from the stage"; onClicked: { win.colourFor = ""; Backend.setTool("picker") } } }
            Row { visible: win.colourFor === "stroke"; spacing: 4
                Label { text: "Width"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter; rightPadding: 4 }
                Repeater { model: [2, 4, 6, 10, 16, 24]
                    Seg { required property int modelData; text: modelData; on: Math.round(Backend.strokeWidth) === modelData; onClicked: Backend.setStrokeWidth(modelData) } } } } }
    MouseArea { anchors.fill: parent; z: 39; visible: win.colourFor !== ""; onClicked: win.colourFor = "" }

    // ---------------------------------------------------------------- menus: the frames', a layer's, the file's, export
    MouseArea { anchors.fill: parent; z: 49; visible: win.menu !== null; acceptedButtons: Qt.AllButtons; onClicked: { win.menu = null; win.naming = false } }
    Rectangle { objectName: "menu"; visible: win.menu !== null; z: 50; width: 270; height: menuCol.height + 12; radius: 14; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        x: Math.min(win.width - width - 8, win.menu ? win.menu.x : 0); y: Math.max(8, Math.min(win.height - height - 8, win.menu ? win.menu.y - (win.menu.kind === "frames" || win.menu.kind === "layer" ? height : 0) : 0))
        Column { id: menuCol; x: 6; y: 6; width: parent.width - 12; spacing: 1
            readonly property string kind: win.menu ? win.menu.kind : ""
            readonly property var lay: win.menu && win.menu.i !== undefined ? (Backend.layers[win.menu.i] || {}) : {}
            readonly property var opts: Backend.exportOptions
            TextBox { id: nameBox; objectName: "nameBox"; visible: win.naming && menuCol.kind === "file"; width: parent.width; height: 32; placeholder: "A name for it"
                onAccepted: { Backend.rename(text); win.naming = false; win.menu = null }
                Keys.onEscapePressed: win.naming = false }
            Repeater {
                model: menuCol.kind === "frames" ? [
                        ["Insert Keyframe", "F6", "key"], ["Insert Empty Keyframe", "F7", "blank"], ["New Drawing (" + (Backend.step === 1 ? "on ones" : Backend.step === 2 ? "on twos" : "on threes") + ")", "D", "draw"],
                        ["Insert Frame", "F5", "frame"], ["Remove Frames", "Shift+F5", "unframe"],
                        win.here.isKey && !win.here.first ? ["Clear Keyframe", "", "clear"] : null, ["-"],
                        ["Copy Frames", "Ctrl+Alt+C", "copy"], ["Paste Frames", "Ctrl+Alt+V", "paste"], ["Empty These Frames", "", "empty"], ["Reverse", "", "reverse"],
                        ["Hold Each Drawing 1 Frame", "", "hold:1"], ["Hold Each Drawing 2 Frames", "", "hold:2"], ["Hold Each Drawing 3 Frames", "", "hold:3"], ["-"],
                        win.here.tween ? ["Remove Tween", "", "untween"] : ["Create Move Tween", "", "tween"],
                        win.here.tween !== "shape" && win.here.kind === "art" ? ["Create Morph Tween", "", "morph"] : null,
                        win.here.tween ? ["Ease: Steady", win.here.ease === "linear" ? "✓" : "", "ease:linear"] : null,
                        win.here.tween ? ["Ease: Speed Up", win.here.ease === "in" ? "✓" : "", "ease:in"] : null,
                        win.here.tween ? ["Ease: Slow Down", win.here.ease === "out" ? "✓" : "", "ease:out"] : null,
                        win.here.tween ? ["Ease: Smooth", win.here.ease === "inout" ? "✓" : "", "ease:inout"] : null,
                        win.here.tween ? ["More Easing…", "", "easing"] : null].filter(function (x) { return x !== null })
                    : menuCol.kind === "layer" ? (menuCol.lay.kind === "sound" ? [["Lip Sync a Mouth to This…", "", "lip"], ["-"], ["Start at the Playhead", "", "snd:start"], ["Louder", "", "snd:up"], ["Quieter", "", "snd:down"], ["-"], ["Delete", "", "ldelete"]]
                        : [["Rename…", "", "lrename"], ["Duplicate", "", "ldup"], menuCol.lay.kind === "folder" ? null : ["Put in a New Folder", "", "lfolder"],
                           menuCol.lay.parent ? ["Take Out of the Folder", "", "lout"] : null, ["-"],
                           ["Opacity 100%", menuCol.lay.opacity > 0.99 ? "✓" : "", "op:1"], ["Opacity 75%", Math.abs(menuCol.lay.opacity - 0.75) < 0.01 ? "✓" : "", "op:0.75"],
                           ["Opacity 50%", Math.abs(menuCol.lay.opacity - 0.5) < 0.01 ? "✓" : "", "op:0.5"], ["Opacity 25%", Math.abs(menuCol.lay.opacity - 0.25) < 0.01 ? "✓" : "", "op:0.25"], ["-"],
                           ["Delete", "", "ldelete"]].filter(function (x) { return x !== null }))
                    : menuCol.kind === "export" ? [["MP4 Video", "with sound", "x:mp4"], ["WebM Video", "with sound", "x:webm"], ["GIF", "", "x:gif"], ["Animated WebP", "web", "x:webp"],
                                                   ["Animated PNG", "web", "x:apng"], ["Animated SVG", "web, vector", "x:svg"], ["Sprite Sheet", "games, Godot", "x:sheet"], ["PNG Frames", "", "x:png"], ["-"],
                                                   ["See-Through Background", menuCol.opts.bg ? "" : "✓", "o:bg"], ["Size " + Math.round((menuCol.opts.scale || 1) * 100) + "%", "change", "o:scale"],
                                                   ["Only the Chosen Frames", menuCol.opts.range === "chosen" ? "✓" : "", "o:range"]]
                    : menuCol.kind === "file" ? [["New…", "Ctrl+N", "new"], ["Open…", "Ctrl+O", "open"], ["Save", "Ctrl+S", "save"], ["Save As…", "Ctrl+Shift+S", "saveas"], ["Name It…", "", "name"], ["-"],
                                                 ["Add a Sound…", "", "sound"], ["Lip Sync…", "", "lipsync"], ["Background Colour…", "", "bg"], ["Show the Tips Again", "", "tips"]] : []
                Item { required property var modelData; width: menuCol.width; height: modelData[0] === "-" ? 9 : 30
                    Rectangle { visible: parent.modelData[0] === "-"; y: 4; width: parent.width; height: 1; color: Theme.t.islandLine }
                    Pressable { visible: parent.modelData[0] !== "-"; objectName: "do-" + (parent.modelData[2] || ""); anchors.fill: parent; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: { var what = parent.modelData[2]; if (what !== "name" && what.indexOf("o:") !== 0) win.menu = null; win.act(what) }
                        Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: parent.parent.modelData[0]; font.pixelSize: 13 }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: parent.parent.modelData[1] || ""; font.pixelSize: 11; secondary: true } } } } } }
    function act(what) {
        var i = menu && menu.i !== undefined ? menu.i : Backend.layer
        if (what === "key") Backend.insertKeyframe()
        else if (what === "blank") Backend.insertBlankKeyframe()
        else if (what === "draw") Backend.newDrawing()
        else if (what === "frame") Backend.insertFrame()
        else if (what === "unframe") Backend.removeFrames()
        else if (what === "clear") Backend.clearKeyframe()
        else if (what === "copy") Backend.copyFrames()
        else if (what === "paste") Backend.pasteFrames()
        else if (what === "empty") Backend.clearFrames()
        else if (what === "reverse") Backend.reverseFrames()
        else if (what.indexOf("hold:") === 0) Backend.holdFrames(parseInt(what.slice(5)))
        else if (what === "tween") Backend.setTweenKind("motion")
        else if (what === "morph") Backend.setTweenKind("shape")
        else if (what === "untween") Backend.setTweenKind("")
        else if (what === "easing") showEase = true
        else if (what.indexOf("ease:") === 0) Backend.setEase(what.slice(5))
        else if (what.indexOf("x:") === 0) exportAs(what.slice(2))
        else if (what === "o:bg") Backend.setExportOption("bg", !Backend.exportOptions.bg)
        else if (what === "o:scale") { var s = [0.25, 0.5, 1, 2, 4]; Backend.setExportOption("scale", s[(s.indexOf(Backend.exportOptions.scale) + 1) % s.length]) }
        else if (what === "o:range") Backend.setExportOption("range", Backend.exportOptions.range === "chosen" ? "all" : "chosen")
        else if (what === "new") Backend.showStartScreen()
        else if (what === "open") openFile()
        else if (what === "save") Backend.save()
        else if (what === "saveas") saveAs()
        else if (what === "name") { naming = true; nameBox.text = Backend.title; nameBox.input.forceActiveFocus(); nameBox.input.selectAll() }
        else if (what === "sound") addSound()
        else if (what === "bg") colourFor = "bg"
        else if (what === "tips") Backend.showTips()
        else if (what === "lipsync") showLip = true
        else if (what === "lip") { Backend.setLipSound((Backend.layers[i] || {}).id || ""); showLip = true }
        else if (what === "lrename") { renaming = i; renameBox.text = (Backend.layers[i] || {}).name || ""; renameBox.input.forceActiveFocus(); renameBox.input.selectAll() }
        else if (what === "ldup") Backend.duplicateLayer()
        else if (what === "lfolder") Backend.addFolder()
        else if (what === "lout") Backend.leaveFolder(i)
        else if (what === "ldelete") Backend.deleteLayer()
        else if (what.indexOf("op:") === 0) Backend.setLayer(i, "opacity", parseFloat(what.slice(3)))
        else if (what === "snd:start") Backend.setSound(i, "start", Backend.frame)
        else if (what === "snd:up") Backend.setSound(i, "volume", Math.min(2, ((Backend.layers[i] || {}).sound || {}).volume * 1.25))
        else if (what === "snd:down") Backend.setSound(i, "volume", ((Backend.layers[i] || {}).sound || {}).volume / 1.25)
    }

    // ---------------------------------------------------------------- the first-run tips
    Rectangle { id: tip; objectName: "tip"; visible: Backend.tipStep < Backend.tips && !Backend.showStart; z: 80; width: 320; height: tipCol.height + 24; radius: 14
        color: Theme.t.accent
        readonly property var spots: [[70, 120], [win.names + 40, timeline.y - height - 16], [win.width - width - 20, 60], [win.width - width - 200, 60]]
        readonly property var says: [
            ["Draw here", "Pick a tool on the left: the brush, shapes, words, and the paint bucket for colouring in between lines."],
            ["The timeline", "A row for each layer. Dots are keyframes, where a drawing changes. Press D for a new drawing a step along, with the last one showing faintly to draw over."],
            ["Make It Move", "Gives a drawing a ready-made motion (pop in, hop, float, drop and bounce), as keyframes you can change."],
            ["Play it", "Press Enter to watch. It saves as you go; Export makes a video, a GIF, or a sprite sheet for a game."]]
        x: spots[Math.min(Backend.tipStep, 3)][0]; y: spots[Math.min(Backend.tipStep, 3)][1]
        Column { id: tipCol; x: 14; y: 12; width: parent.width - 28; spacing: 6
            Label { text: tip.says[Math.min(Backend.tipStep, 3)][0]; color: Theme.t.onAccent; font.weight: Font.DemiBold; font.pixelSize: 14 }
            Label { width: parent.width; wrapMode: Text.Wrap; color: Theme.t.onAccent; font.pixelSize: 12; text: tip.says[Math.min(Backend.tipStep, 3)][1] }
            Row { spacing: 8
                Pressable { objectName: "tipNext"; width: nextL.width + 20; height: 28; radius: 9; color: Qt.rgba(1, 1, 1, hovered ? 0.32 : 0.22); onClicked: Backend.nextTip()
                    Label { id: nextL; anchors.centerIn: parent; text: Backend.tipStep + 1 >= Backend.tips ? "Got It" : "Next"; color: Theme.t.onAccent; font.weight: Font.DemiBold } }
                Pressable { visible: Backend.tipStep + 1 < Backend.tips; width: skipL.width + 20; height: 28; radius: 9; color: "transparent"; onClicked: Backend.skipTips()
                    Label { id: skipL; anchors.centerIn: parent; text: "Skip Tips"; color: Theme.t.onAccent } }
                Label { text: (Backend.tipStep + 1) + " of " + Backend.tips; color: Theme.t.onAccent; opacity: 0.8; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter } } } }

    // ---------------------------------------------------------------- the start screen
    Rectangle { objectName: "startScreen"; visible: Backend.showStart; z: 100; anchors.fill: parent; color: Qt.alpha(Theme.t.appBase, 0.97)
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: function (w) { w.accepted = true } }
        Flickable { anchors { fill: parent; topMargin: 70; leftMargin: 60; rightMargin: 60; bottomMargin: 20 } contentHeight: startCol.height + 40; boundsBehavior: Flickable.StopAtBounds; clip: true
            Column { id: startCol; width: parent.width; spacing: 18
                Label { text: "What will you make?"; font.pixelSize: 30; font.weight: Font.DemiBold }
                Label { text: "Pick a size to start drawing, or open a scene that already moves and change it."; secondary: true; font.pixelSize: 14 }
                Label { text: "Start from a size"; font.pixelSize: 13; font.weight: Font.DemiBold; topPadding: 6 }
                Flow { width: parent.width; spacing: 12
                    Repeater { model: Backend.templates
                        Pressable { required property var modelData; objectName: "tmpl-" + modelData.id; width: 196; height: 150; radius: 14
                            color: hovered ? Qt.alpha(Theme.t.accent, 0.14) : Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
                            onClicked: Backend.startFrom(modelData.id)
                            Item { x: 0; y: 12; width: parent.width; height: 62
                                Rectangle { anchors.centerIn: parent; readonly property real k: Math.min(96 / parent.parent.modelData.w, 56 / parent.parent.modelData.h)
                                    width: parent.parent.modelData.w * k; height: parent.parent.modelData.h * k; radius: 4; color: "white"; border.width: 1; border.color: Theme.t.islandLine } }
                            Column { x: 14; y: 84; width: parent.width - 28; spacing: 2
                                Label { text: parent.parent.modelData.name; font.weight: Font.DemiBold; font.pixelSize: 13 }
                                Label { width: parent.width; text: parent.parent.modelData.about; font.pixelSize: 11; secondary: true; wrapMode: Text.Wrap; maximumLineCount: 2 } } } } }
                Label { text: "Or open a starter scene"; font.pixelSize: 13; font.weight: Font.DemiBold; topPadding: 6 }
                Flow { width: parent.width; spacing: 12
                    Repeater { model: Backend.starterScenes
                        Pressable { required property var modelData; objectName: "starter-" + modelData.id; width: 250; height: 74; radius: 14
                            color: hovered ? Qt.alpha(Theme.t.accent, 0.14) : Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
                            onClicked: Backend.openStarter(modelData.id)
                            Rectangle { x: 12; anchors.verticalCenter: parent.verticalCenter; width: 46; height: 46; radius: 12; color: Qt.alpha(Theme.t.accent, 0.18)
                                Glyph { anchors.centerIn: parent; size: 20; ink: Theme.t.accent
                                    name: ({ ball: "play", title: "type", blink: "smile", board: "slides" })[parent.parent.modelData.id] || "play" } }
                            Column { x: 70; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 80; spacing: 2
                                Label { text: parent.parent.modelData.name; font.weight: Font.DemiBold; font.pixelSize: 13 }
                                Label { width: parent.width; text: parent.parent.modelData.about; font.pixelSize: 11; secondary: true; elide: Text.ElideRight } } } } }
                Label { visible: Backend.recent.length > 0; text: "Recent"; font.pixelSize: 13; font.weight: Font.DemiBold; topPadding: 6 }
                Column { width: parent.width; spacing: 4
                    Repeater { model: Backend.recent
                        Pressable { required property var modelData; width: Math.min(520, startCol.width); height: 40; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: Backend.open(modelData.path)
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "file"; size: 15 }
                            Label { x: 36; anchors.verticalCenter: parent.verticalCenter; text: parent.modelData.name; font.pixelSize: 13 }
                            Label { anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } text: parent.modelData.folder; font.pixelSize: 11; secondary: true; elide: Text.ElideLeft; width: 240; horizontalAlignment: Text.AlignRight } } } }
                Row { spacing: 8; topPadding: 4
                    Seg { icon: "folderopen"; text: "Open…"; onClicked: win.openFile() }
                    Seg { objectName: "startClose"; icon: "x"; text: "Keep Going with " + Backend.title; onClicked: Backend.closeStart() } } } } }
}
