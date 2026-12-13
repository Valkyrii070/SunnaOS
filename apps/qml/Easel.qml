import QtQuick
import Huginn.Easel

// Easel, "studio": the canvas floats on the glass and fills the window. Tools are a tall island at the left, the
// tool's own settings an island across the top, colour and layers a tall island at the right, and the light comes
// from the middle, behind the picture. Pixel and Vector switch what the tools are, like two benches in one studio.
GlassWindow {
    id: win
    // A file dragged onto the window: a picture becomes a layer of the one that's open; a document of Easel's own kinds, or
    // anything when none is open, opens.
    dropOpens: !dragger.dragging                        // (its own picture, on its way out, isn't for here)
    DragOut { id: dragger; shelf: Backend.dragShelf; onTrouble: function (why, bad) { toast.say(why, bad) } }
    readonly property var documents: /\.(easel|ora|psd)$/i
    function addsLayers(paths) { return Backend.hasDoc && !paths.some(function (p) { return documents.test(p) }) }
    dropLabel: dropPaths.length && addsLayers(dropPaths) ? (dropPaths.length > 1 ? "Drop to add as layers" : "Drop to add as a layer") : ""
    title: "Easel"; glow: "centre"; glowY: 0.5; width: 1320; height: 840; minimumWidth: 980; minimumHeight: 600
    onSheetChanged: { if (sheet !== "filter") Backend.endPreview(); if (sheet !== "range") Backend.endRange()
        if (sheet === "" && Backend.hasDoc) Qt.callLater(function () { view.forceActiveFocus() })   // (the tool keys work again at once)
        else if (sheet !== "") Qt.callLater(function () { win.focusInSheet(true, null) }) }          // (and into a sheet as it opens)
    // the keyboard stays in an open sheet: Tab and Shift+Tab go round its controls, never to the panels behind it
    function inSheet(it) { for (var p = it; p; p = p.parent) if (p === card) return true; return false }
    function focusInSheet(forward, from) {
        var it = from || card, n = 0
        do { it = it.nextItemInFocusChain(forward); n++ } while (it && !inSheet(it) && n < 400)
        if (it && inSheet(it)) it.forceActiveFocus(forward ? Qt.TabFocusReason : Qt.BacktabFocusReason) }
    Shortcut { sequence: "Tab"; enabled: win.sheet !== ""; onActivated: win.focusInSheet(true, win.activeFocusItem) }
    Shortcut { sequence: "Backtab"; enabled: win.sheet !== ""; onActivated: win.focusInSheet(false, win.activeFocusItem) }
    property bool proofOpen: false                // the proofing island beside the layers
    property string sheet: ""                     // which sheet is open (new, open, save, export, colour, canvas, imagesize, filter, ...)
    property var sheetData: ({})
    property string browseAt: ""
    property bool menuOpen: false
    // the menu's six columns stay clear of the panel on the right: narrower columns, then (in a narrow window) two rows of them
    readonly property int menuRoom: width - 120 - 316 - 24
    readonly property int menuCol: Math.max(128, Math.min(170, Math.floor((menuRoom - 5 * 18) / 6)))
    readonly property bool twoCols: Backend.tools.length * 33 + 190 > height - 90
    onTwoColsChanged: view.setPads(twoCols ? 112 : 76, 60, 312, 64)
    property bool textOpen: false
    property string colourFor: "fg"
    readonly property var p: Backend.picked
    readonly property bool shapeTool: ["pointer", "rect", "ellipse", "line", "star", "pen"].indexOf(Backend.toolName) >= 0
    readonly property string fill2: win.p.count ? (win.p.fill2 || "") : (Backend.shapeStyle.fill2 || "")
    readonly property var glyphs: ({ move: "move", select: "select", ellipsesel: "oval", lasso: "lasso", wand: "wand", quick: "sparkle", subject: "user", brush: "brush", eraser: "eraser", fill: "bucket",
                                     gradient: "sliders", picker: "picker", text: "type", crop: "crop", hand: "hand", zoom: "zoom", pointer: "forward", pen: "pen",
                                     rect: "box", ellipse: "oval", line: "edit", star: "star", transform: "transform", clone: "stamp", heal: "bandage", nodes: "nodes",
                                     dodge: "sun", smudge: "drop", liquify: "wind" })
    function say(msg, bad) { toast.say(msg, bad) }
    function history() { if (Backend.hasDoc) open("history") }
    function open(kind, data) { sheet = kind; sheetData = data || ({}); menuOpen = false }
    function startBrowse(folder) { browseAt = folder || Backend.suggestedFolder() }
    Connections { target: Backend
        function onSaid(msg, bad) { toast.say(msg, bad) }
        function onKept(good) {
            if (Backend.saving || !win.afterSave) return
            var act = win.afterSave
            win.afterSave = null
            if (good) win.replaceDoc(act) }                // (changed again meanwhile: asked about, as ever)
        function onEditText(text, x, y) { textBox.many = text; win.textOpen = true; textBox.focusIn() } }
    Component.onCompleted: if (!Backend.hasDoc) open("new")

    // shortcuts that hold the Control key (single keys belong to the canvas, so typing in a box is never taken). Not while a
    // sheet is open or a box has the keyboard (Ctrl+A, Ctrl+Z and Ctrl+C are the text's then), nor while a folder is worked through
    readonly property bool keysFree: win.sheet === "" && !win.typingText && !Backend.batchState.on
    // Escape: the picture's menu, then the main menu, then a sheet (Cancel); the canvas has its own Escape after that
    Shortcut { sequence: "Escape"; enabled: win.ctxKind !== "" || win.menuOpen || (win.sheet !== "" && !(win.sheet === "new" && !Backend.hasDoc))
        onActivated: { if (win.ctxKind !== "") win.ctxKind = ""; else if (win.menuOpen) win.menuOpen = false; else win.sheet = "" } }
    Shortcut { sequences: [StandardKey.Close]; enabled: win.sheet === "" && Backend.hasDoc && !Backend.batchState.on; onActivated: win.replaceDoc(function () { Backend.closeDoc(); win.open("new") }) }
    // the keyboard goes back to the canvas when a sheet or menu closes (so B, E and the other tool keys work at once)
    onMenuOpenChanged: if (!menuOpen && sheet === "" && Backend.hasDoc) Qt.callLater(function () { view.forceActiveFocus() })
    // A new picture, or another opened, in place of one with unsaved changes: asked first
    // (while it's being saved: once that's done, and only if it worked)
    property var afterSave: null
    function replaceDoc(act) {
        if (Backend.saving) { afterSave = act; say("Saving first…", false) }
        else if (Backend.hasDoc && Backend.dirty) open("discard", { act: act })
        else act() }
    // Save, in the background; a picture with no file yet: the sheet asks where. `act` (or null) is done once it's saved.
    function save(act) {
        if (Backend.save()) { if (act) replaceDoc(act) }
        else { startBrowse(""); open("save", { name: Backend.suggestedName(), act: act }) } }
    openDropped: function (paths) {
        if (Backend.batchState.on) return
        sheet = ""
        if (addsLayers(paths)) { Backend.addPictures(paths); return }
        var first = paths.filter(function (p) { return documents.test(p) })[0] || paths[0]
        replaceDoc(function () { Backend.openDropped(first) }) }
    // Closing the window: a save still going is finished first, and changes that aren't saved are asked about (quitting asks the
    // window to close too; the demo has nothing to lose, and just goes)
    property bool closeNow: false
    onClosing: function (c) {
        if (demo || closeNow || !Backend.hasDoc || Backend.batchState.on || !(Backend.saving || Backend.dirty)) return
        c.accepted = false
        replaceDoc(function () { Backend.closeDoc(); win.closeNow = true; win.close() }) }
    Shortcut { sequences: [StandardKey.Undo]; enabled: win.keysFree; onActivated: Backend.undo() }
    Shortcut { sequences: [StandardKey.Redo, "Ctrl+Shift+Z"]; enabled: win.keysFree; onActivated: Backend.redo() }
    Shortcut { sequences: [StandardKey.New]; enabled: win.sheet === "" && !Backend.batchState.on; onActivated: win.open("new") }
    Shortcut { sequences: [StandardKey.Open]; enabled: win.sheet === "" && !Backend.batchState.on; onActivated: { win.startBrowse(""); win.open("open") } }
    Shortcut { sequences: [StandardKey.Save]; enabled: win.sheet === "" && !Backend.batchState.on; onActivated: if (Backend.hasDoc) win.save(null) }
    Shortcut { sequence: "Ctrl+Shift+S"; enabled: win.sheet === "" && !Backend.batchState.on; onActivated: if (Backend.hasDoc) { win.startBrowse(""); win.open("save", { name: Backend.suggestedName() }) } }
    Shortcut { sequence: "Ctrl+E"; enabled: win.sheet === "" && !Backend.batchState.on; onActivated: if (Backend.hasDoc) { win.startBrowse(""); win.open("export", { name: Backend.suggestedName(), format: "png", quality: 0.9 }) } }
    Shortcut { sequences: [StandardKey.Copy]; enabled: win.keysFree && !win.textOpen; onActivated: Backend.copy(false) }
    Shortcut { sequence: "Ctrl+Alt+C"; enabled: win.keysFree && !win.textOpen; onActivated: Backend.copyWhole() }
    Shortcut { sequences: [StandardKey.Cut]; enabled: win.keysFree && !win.textOpen; onActivated: Backend.copy(true) }
    Shortcut { sequences: [StandardKey.Paste]; enabled: win.keysFree && !win.textOpen; onActivated: Backend.paste() }
    Shortcut { sequences: [StandardKey.SelectAll]; enabled: win.keysFree && !win.textOpen; onActivated: Backend.selectAll() }
    Shortcut { sequence: "Ctrl+D"; enabled: win.keysFree; onActivated: Backend.deselect() }
    Shortcut { sequence: "Ctrl+Shift+I"; enabled: win.keysFree; onActivated: Backend.invertSelection() }
    Shortcut { sequence: "Ctrl+J"; enabled: win.keysFree; onActivated: Backend.duplicateLayer() }
    Shortcut { sequence: "Ctrl+T"; enabled: win.keysFree; onActivated: Backend.startTransform() }
    Shortcut { sequence: "Ctrl+Shift+N"; enabled: win.keysFree; onActivated: Backend.addLayer("pixel") }
    Shortcut { sequence: "Ctrl+G"; enabled: win.keysFree; onActivated: Backend.groupLayer() }
    Shortcut { sequence: "Ctrl+Shift+G"; enabled: win.keysFree; onActivated: Backend.ungroup() }
    Shortcut { sequence: "Ctrl+Alt+G"; enabled: win.keysFree; onActivated: Backend.clipLayer() }
    Shortcut { sequence: "Ctrl+R"; enabled: win.keysFree; onActivated: Backend.setRulers(!Backend.rulersOn) }
    Shortcut { sequence: "Ctrl+;"; enabled: win.keysFree; onActivated: Backend.setSnap(!Backend.snapOn) }
    Shortcut { sequence: "Ctrl+0"; enabled: win.keysFree; onActivated: view.fit() }
    Shortcut { sequence: "Ctrl+1"; enabled: win.keysFree; onActivated: view.actualSize() }
    // Judging colour: an adjustment layer's controls are open (Curves, Levels, Hue & Saturation…) or the picture is
    // being proofed. The window drops its own colour and light meanwhile (Theme.setJudging), so nothing tints what's
    // being judged, and night light can step aside (Settings › Displays).
    readonly property bool judgingColour: Backend.hasDoc && (!!Backend.activeLayer.adjust || !!Backend.colour.proofing)
    onJudgingColourChanged: Theme.setJudging(judgingColour)
    Component.onDestruction: Theme.setJudging(false)
    Shortcut { sequence: "Ctrl+Y"; enabled: win.keysFree; onActivated: if (Backend.hasDoc) Backend.setProof("on", !Backend.colour.proofing) }
    Shortcut { sequence: "Ctrl+Shift+Y"; enabled: win.keysFree; onActivated: if (Backend.hasDoc) { if (!Backend.colour.proofing) Backend.setProof("on", true); Backend.setProof("gamut", !Backend.colour.gamut) } }
    Shortcut { sequences: ["Ctrl+=", "Ctrl++"]; onActivated: view.setZoom(view.zoom * 1.25) }
    Shortcut { sequence: "Ctrl+-"; onActivated: view.setZoom(view.zoom / 1.25) }

    // ---------------------------------------------------------------- the canvas, under everything
    // a pen on a drawing tablet: its pressure, for the brush (the view gets the strokes themselves)
    PointHandler { acceptedDevices: PointerDevice.Stylus; target: null; grabPermissions: PointerHandler.ApprovesTakeOverByAnything
        onPointChanged: if (active) Backend.setPressure(point.pressure > 0 ? point.pressure : 1.0) }
    Rectangle { visible: Backend.busyText !== ""; z: 20; anchors.centerIn: parent; width: busyL.width + 40; height: 44; radius: 22; color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
        Label { id: busyL; anchors.centerIn: parent; text: Backend.busyText } }
    EaselView { id: view; anchors.fill: parent; backend: Backend; visible: Backend.hasDoc
        onMenuWanted: function (x, y, colour) { var g = view.mapToItem(win.contentItem, x, y); win.menuAt(g.x, g.y, "canvas", colour) }
        Component.onCompleted: setPads(win.twoCols ? 112 : 76, 60, 312, 64) }

    // ---------------------------------------------------------------- small parts
    component Chip: Rectangle {        // a colour you can click (or Tab to, and press Space or Return: the screen reader says which colour)
        id: chip
        property color c: "transparent"
        property bool none: false
        property string name: ""
        width: 26; height: 26; radius: 7; border.width: activeFocus ? 2 : 1; border.color: activeFocus ? Theme.t.accent : Theme.t.islandLine; clip: true; color: "#FFFFFF"
        activeFocusOnTab: true
        Accessible.role: Accessible.Button; Accessible.focusable: true
        Accessible.name: (name || "Colour") + ": " + (none ? "none" : String(c))
        Accessible.onPressAction: press()
        function press() { for (var i = 0; i < children.length; i++) if (children[i].acceptedButtons !== undefined && children[i].enabled) { children[i].clicked(null); return } }
        Keys.onPressed: function (e) { if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { press(); e.accepted = true } }
        Image { anchors.fill: parent; source: ""; visible: false }
        Rectangle { anchors.fill: parent; anchors.margins: 1; radius: 6; color: parent.none ? "transparent" : parent.c }
        Rectangle { visible: parent.none; width: parent.width * 1.3; height: 2; color: Theme.t.danger; rotation: -45; anchors.centerIn: parent }
    }
    component Slide: Row {            // a labelled slider for the bars
        id: sl
        property string label: ""
        property real value: 0
        property real from: 0
        property real to: 1
        property string unit: ""
        property int digits: 0
        property real scale: 100
        property int w: 120
        readonly property bool tight: Window.width > 0 && Window.width < 1560   // (a narrow window: the bar fits without the numbers)
        signal moved(real v)
        signal begin()
        spacing: tight ? 5 : 8; anchors.verticalCenter: parent ? parent.verticalCenter : undefined
        Label { text: sl.label; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
        SetSlider { width: Math.round(sl.w * (sl.tight ? 0.7 : 1)); anchors.verticalCenter: parent.verticalCenter; value: (sl.value - sl.from) / (sl.to - sl.from)
            name: sl.label; valueText: (sl.value * sl.scale).toFixed(sl.digits) + sl.unit           // (Tab reaches it; the arrows move it)
            onMoved: function (v) { sl.moved(sl.from + v * (sl.to - sl.from)) } }
        Label { visible: !sl.tight; text: (sl.value * sl.scale).toFixed(sl.digits) + sl.unit; font.pixelSize: 11; font.family: Theme.t.fontMono; width: 30; anchors.verticalCenter: parent.verticalCenter }
    }

    // ---------------------------------------------------------------- the start: something new, or something to open
    Item { visible: !Backend.hasDoc && win.sheet !== "open"; anchors.fill: parent
        Column { anchors.centerIn: parent; spacing: 22; width: Math.min(parent.width - 120, 900)
            Column { spacing: 4
                Label { text: "Start a picture"; font.pixelSize: 30; font.weight: Font.Light }
                Label { text: "Pixel layers for painting and photos, vector layers for shapes and type: both in one picture."; secondary: true } }
            Flow { width: parent.width; spacing: 12
                Repeater { model: Backend.presets
                    Pressable { required property var modelData; width: 164; height: 132; radius: 16; color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                        onClicked: Backend.newDoc(modelData.w, modelData.h, startBg.value)
                        Rectangle { readonly property real k: Math.min(120 / modelData.w, 62 / modelData.h); width: modelData.w * k; height: modelData.h * k; y: 14
                            anchors.horizontalCenter: parent.horizontalCenter; radius: 4; color: startBg.value === "transparent" ? "transparent" : startBg.value
                            border.width: 1; border.color: Theme.t.islandLine }
                        Label { x: 12; y: 88; text: modelData.name; font.weight: Font.DemiBold; font.pixelSize: 13 }
                        Label { x: 12; y: 106; text: modelData.w + " × " + modelData.h; secondary: true; font.pixelSize: 11 } } }
                Pressable { width: 164; height: 132; radius: 16; color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                    onClicked: win.open("custom", { w: "1600", h: "1200" })
                    Glyph { anchors.horizontalCenter: parent.horizontalCenter; y: 30; name: "plus"; size: 30; ink: Theme.t.accent }
                    Label { x: 12; y: 88; text: "Your own size"; font.weight: Font.DemiBold; font.pixelSize: 13 }
                    Label { x: 12; y: 106; text: "Any width and height"; secondary: true; font.pixelSize: 11 } } }
            Row { spacing: 12
                Label { text: "Background"; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                SetChoice { id: startBg; each: 104; value: "#FFFFFF"; options: [["#FFFFFF", "White"], ["#14171C", "Black"], ["transparent", "See-through"]]; onPicked: function (v) { value = v } }
                Item { width: 24; height: 1 }
                Btn { text: "Open a Picture…"; onClicked: { win.startBrowse(""); win.open("open") } } }
            // pictures whose changes were never saved, from a time Easel didn't close properly
            Column { visible: Backend.recoverable.length > 0; spacing: 8; width: parent.width
                Label { text: "NOT SAVED: RECOVERED"; secondary: true; font.pixelSize: 11; font.weight: Font.DemiBold }
                Flow { width: parent.width; spacing: 8
                    Repeater { model: Backend.recoverable
                        Pressable { required property var modelData; width: 214; height: 50; radius: 12; color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.accent
                            onClicked: Backend.recover(modelData.path)
                            Glyph { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "image"; size: 18; ink: Theme.t.accent }
                            Column { x: 40; width: parent.width - 76; anchors.verticalCenter: parent.verticalCenter
                                Label { width: parent.width; text: modelData.name; elide: Text.ElideMiddle; font.pixelSize: 12; font.weight: Font.DemiBold }
                                Label { width: parent.width; text: modelData.when; font.pixelSize: 10; secondary: true } }
                            Seg { anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } icon: "x"; tip: "Throw this copy away"; onClicked: Backend.forgetRecovered(modelData.path) } } } } }
            Column { visible: Backend.recent.length > 0; spacing: 8; width: parent.width
                Label { text: "RECENT"; secondary: true; font.pixelSize: 11; font.weight: Font.DemiBold }
                Flow { width: parent.width; spacing: 8
                    Repeater { model: Backend.recent
                        Pressable { required property var modelData; width: 214; height: 50; radius: 12; color: hovered ? Theme.t.hover : Theme.t.group
                            onClicked: Backend.open(modelData.path)
                            Glyph { x: 12; anchors.verticalCenter: parent.verticalCenter; name: "image"; size: 18; ink: Theme.t.accent }
                            Column { x: 40; width: parent.width - 52; anchors.verticalCenter: parent.verticalCenter
                                Label { width: parent.width; text: modelData.name; elide: Text.ElideMiddle; font.pixelSize: 12; font.weight: Font.DemiBold }
                                Label { width: parent.width; text: modelData.folder; elide: Text.ElideLeft; font.pixelSize: 10; secondary: true } } } } } }
        } }

    islands: [
        // the file island, next to the name
        Island { id: fileIsland; visible: true; x: win.lifted ? win.titleEnd + 10 : 120; y: win.topY
            Label { visible: Backend.hasDoc; text: Backend.docName + (Backend.saving ? "  saving…" : Backend.dirty ? "  •" : ""); font.pixelSize: 12; secondary: true; leftPadding: 6; rightPadding: 4
                width: Math.min(implicitWidth, 200); elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter }
            Seg { icon: "list"; tip: "Menu"; on: win.menuOpen; onClicked: win.menuOpen = !win.menuOpen }
            Seg { icon: "plus"; tip: "New (Ctrl+N)"; onClicked: win.open("new") }
            Seg { icon: "folder"; tip: "Open (Ctrl+O)"; onClicked: { win.startBrowse(""); win.open("open") } }
            Seg { visible: Backend.hasDoc; icon: "download"; tip: "Save (Ctrl+S)"; onClicked: win.save(null) }
            Seg { visible: Backend.hasDoc; icon: "share"; tip: "Export (Ctrl+E)"; onClicked: { win.startBrowse(""); win.open("export", { name: Backend.suggestedName(), format: "png", quality: 0.9 }) } }
            DragOut.Handle { visible: Backend.hasDoc; text: ""; tip: "Drag the picture to a folder or another app. A click copies all of it (Ctrl+Alt+C)"
                out: dragger; ask: function (ticket) { Backend.dragOut(ticket) }; onClicked: Backend.copyWhole() }
            IslandGap { visible: Backend.hasDoc }
            Seg { visible: Backend.hasDoc; icon: "undo"; tip: "Undo (Ctrl+Z)" + (Backend.steps.length ? ": " + Backend.steps[Backend.steps.length - 1] : ""); enabled: Backend.canUndo; opacity: enabled ? 1 : 0.4; onClicked: Backend.undo() }
            Seg { visible: Backend.hasDoc; icon: "redo"; tip: "Redo (Ctrl+Shift+Z)"; enabled: Backend.canRedo; opacity: enabled ? 1 : 0.4; onClicked: Backend.redo() }
            Seg { visible: Backend.hasDoc; icon: "history"; tip: "History: every step, to go back to any"; on: win.sheet === "history"; onClicked: win.sheet === "history" ? win.sheet = "" : win.history() }
        },
        // the tool's own settings
        Island { id: ctx; visible: Backend.hasDoc; x: fileIsland.x + fileIsland.width + 10; y: win.topY
            Label { text: ({ move: "Move", select: "Rectangle", ellipsesel: "Ellipse", lasso: "Lasso", wand: "Magic Wand", quick: "Quick Selection", subject: "Select Subject", brush: "Brush", eraser: "Eraser", fill: "Fill",
                             gradient: "Gradient", picker: "Picker", text: "Text", crop: "Crop", hand: "Hand", zoom: "Zoom", pointer: "Select", pen: "Pen",
                             rect: "Rectangle", ellipse: "Ellipse", line: "Line", star: "Star", transform: "Transform", clone: "Clone", heal: "Heal", nodes: "Points",
                             dodge: "Tone", smudge: "Smudge", liquify: "Liquify" })[Backend.toolName] || ""
                font.pixelSize: 12; font.weight: Font.DemiBold; leftPadding: 8; rightPadding: 4; anchors.verticalCenter: parent.verticalCenter }
            Label { visible: Backend.quickMaskOn; text: "Quick Mask · Q"; font.pixelSize: 11; font.weight: Font.DemiBold; color: Backend.washColour; anchors.verticalCenter: parent.verticalCenter; rightPadding: 8 }
            IslandGap {}
            // free transform
            Row { visible: Backend.toolName === "transform"; spacing: 6; anchors.verticalCenter: parent.verticalCenter
                Label { visible: !Backend.transforming; text: "Click the picture (or press Ctrl+T) to resize, turn or flip the layer, or what's selected"; font.pixelSize: 11; secondary: true; rightPadding: 8; anchors.verticalCenter: parent.verticalCenter }
                Label { visible: Backend.transforming; text: Backend.transformInfo.distorted ? "Distorted" : "W " + (Backend.transformInfo.w || 100) + "%   H " + (Backend.transformInfo.h || 100) + "%   " + (Backend.transformInfo.angle || 0) + "°"
                    font.pixelSize: 11; font.family: Theme.t.fontMono; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
                Label { visible: Backend.transforming; text: win.width < 1560 ? (Backend.transformInfo.distorted ? "Ctrl+Shift: perspective" : "Ctrl: distort")
                                                                   : Backend.transformInfo.distorted ? "Drag a corner or an edge · Ctrl+Shift on a corner: perspective · outside turns"
                                                                   : "Shift: freely · Alt: from the middle · Ctrl: distort · outside turns"; font.pixelSize: 11; secondary: true; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
                Seg { visible: Backend.transforming && !!Backend.transformInfo.distorted; text: "Straighten"; onClicked: Backend.straightenTransform() }
                Seg { visible: Backend.transforming; text: "Flip ↔"; onClicked: Backend.flipTransform("x") }
                Seg { visible: Backend.transforming; text: "Flip ↕"; onClicked: Backend.flipTransform("y") }
                Seg { visible: Backend.transforming; text: "Apply"; on: true; onClicked: Backend.applyTransform() }
                Seg { visible: Backend.transforming; text: "Cancel"; onClicked: Backend.cancelTransform() } }
            // clone and heal
            Row { visible: Backend.toolName === "clone" || Backend.toolName === "heal"; spacing: 10; anchors.verticalCenter: parent.verticalCenter
                SetChoice { visible: Backend.toolName === "heal"; each: 104; value: Backend.healSpot ? "spot" : "point"; options: [["spot", "From around it"], ["point", "From a point"]]
                    anchors.verticalCenter: parent.verticalCenter; onPicked: function (v) { Backend.setHealSpot(v === "spot") } }
                Slide { label: "Size"; value: Backend.brushSize; from: 1; to: 400; scale: 1; w: 90; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Hard"; value: Backend.brushHardness; w: 60; onMoved: function (v) { Backend.setBrush("hardness", v) } }
                Label { text: Backend.toolName === "heal" && Backend.healSpot ? "Paint over a spot: it's filled from around it" : Backend.cloneReady ? "Paint to copy · Alt-click to copy from somewhere else" : "Alt-click where to copy from"
                    font.pixelSize: 11; secondary: true; rightPadding: 8; anchors.verticalCenter: parent.verticalCenter } }
            // editing points
            Row { visible: Backend.toolName === "nodes"; spacing: 4; anchors.verticalCenter: parent.verticalCenter
                Label { text: "Drag points and handles · click a line to add a point · Alt breaks a smooth point"; font.pixelSize: 11; secondary: true; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
                Seg { visible: Backend.nodePicked; text: "Corner ⇄ Smooth"; onClicked: Backend.toggleSmooth() }
                Seg { visible: Backend.nodePicked; text: "Delete Point"; onClicked: Backend.deleteNode() } }
            // dodge, burn, sponge, soften, sharpen
            Row { objectName: "toneBar"; visible: Backend.toolName === "dodge"; spacing: 10; anchors.verticalCenter: parent.verticalCenter
                SetChoice { anchors.verticalCenter: parent.verticalCenter; each: 62; value: Backend.retouchMode
                    options: [["dodge", "Dodge"], ["burn", "Burn"], ["sponge", "Sponge"], ["soften", "Soften"], ["sharpen", "Sharpen"]]; onPicked: function (v) { Backend.setRetouch("mode", v) } }
                SetChoice { visible: Backend.retouchMode === "dodge" || Backend.retouchMode === "burn"; anchors.verticalCenter: parent.verticalCenter; each: 74; value: Backend.retouchRange
                    options: [["shadows", "Shadows"], ["mid", "Midtones"], ["highlights", "Highlights"]]; onPicked: function (v) { Backend.setRetouch("range", v) } }
                Slide { label: "Size"; value: Backend.brushSize; from: 1; to: 400; scale: 1; w: 80; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Strength"; value: Backend.retouchStrength; w: 60; onMoved: function (v) { Backend.setRetouch("strength", v) } } }
            Row { visible: Backend.toolName === "smudge"; spacing: 12; anchors.verticalCenter: parent.verticalCenter
                Slide { label: "Size"; value: Backend.brushSize; from: 1; to: 400; scale: 1; w: 90; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Hard"; value: Backend.brushHardness; w: 60; onMoved: function (v) { Backend.setBrush("hardness", v) } }
                Slide { label: "Strength"; value: Backend.smudgeStrength; w: 60; onMoved: function (v) { Backend.setRetouch("smudge", v) } }
                Label { text: "Drag paint along, like a finger in wet paint"; font.pixelSize: 11; secondary: true; rightPadding: 8; anchors.verticalCenter: parent.verticalCenter } }
            Row { objectName: "liquifyBar"; visible: Backend.toolName === "liquify"; spacing: 10; anchors.verticalCenter: parent.verticalCenter
                SetChoice { anchors.verticalCenter: parent.verticalCenter; each: 62; value: Backend.liquifyMode; options: Backend.liquifyModes; onPicked: function (v) { Backend.setRetouch("liquify", v) } }
                Slide { label: "Size"; value: Backend.brushSize; from: 4; to: 600; scale: 1; w: 90; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Strength"; value: Backend.liquifyStrength; w: 60; onMoved: function (v) { Backend.setRetouch("liquifyStrength", v) } } }
            // brushes
            Row { visible: Backend.toolName === "brush" || Backend.toolName === "eraser"; spacing: 12; anchors.verticalCenter: parent.verticalCenter
                SetPick { text: Backend.brushes.filter(function (b) { return b.id === Backend.brushKey })[0].name; anchors.verticalCenter: parent.verticalCenter
                    onClicked: win.open("brushes") }
                Slide { label: "Size"; value: Backend.brushSize; from: 1; to: 400; scale: 1; unit: ""; w: 96; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Hard"; value: Backend.brushHardness; w: 60; onMoved: function (v) { Backend.setBrush("hardness", v) } }
                Slide { label: "Flow"; value: Backend.brushFlow; w: 60; onMoved: function (v) { Backend.setBrush("flow", v) } }
                Slide { label: "Steady"; value: Backend.brushSmoothing; w: 60; onMoved: function (v) { Backend.setBrush("smoothing", v) } }
                Slide { label: "Opacity"; value: Backend.strokeOpacity; w: 60; onMoved: function (v) { Backend.setBrush("opacity", v) } }
                SetChoice { visible: Backend.penSeen; anchors.verticalCenter: parent.verticalCenter; each: 62; value: Backend.pressureMode
                    options: [["size", "Size"], ["opacity", "Opacity"], ["both", "Both"], ["off", "Off"]]; onPicked: function (v) { Backend.setOption("pressure", v) } }
                Label { visible: Backend.penSeen; anchors.verticalCenter: parent.verticalCenter; text: "← pen pressure"; secondary: true; font.pixelSize: 10 }
                Label { visible: win.width >= 1560; text: "Mirror"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                SetChoice { objectName: "mirrorChoice"; visible: win.width >= 1560; anchors.verticalCenter: parent.verticalCenter; each: 40; value: Backend.symmetryMode
                    options: [["", "Off"], ["x", "↔"], ["y", "↕"], ["xy", "✛"]]; onPicked: function (v) { Backend.setOption("symmetry", v) } }
                Seg { objectName: "mirrorSeg"; visible: win.width < 1560; anchors.verticalCenter: parent.verticalCenter; on: Backend.symmetryMode !== ""
                    text: "Mirror " + ({ "": "off", x: "↔", y: "↕", xy: "✛" })[Backend.symmetryMode]; tip: "Paint mirrored: across, down, both ways or not (click for the next)"
                    onClicked: Backend.setOption("symmetry", ({ "": "x", x: "y", y: "xy", xy: "" })[Backend.symmetryMode]) } }
            // the quick selection brush
            Row { visible: Backend.toolName === "quick"; spacing: 12; anchors.verticalCenter: parent.verticalCenter
                Slide { label: "Size"; value: Backend.brushSize; from: 4; to: 400; scale: 1; unit: ""; w: 96; onMoved: function (v) { Backend.setBrush("size", v) } }
                Slide { label: "Spread"; value: Backend.wandTolerance; onMoved: function (v) { Backend.setBrush("tolerance", v) } }
                Label { text: "Drag over a thing to select it · Alt takes away"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter } }
            // fill and wand
            Row { visible: Backend.toolName === "wand" || (Backend.toolName === "fill" && Backend.personaName === "pixel"); spacing: 12; anchors.verticalCenter: parent.verticalCenter
                Slide { label: "Tolerance"; value: Backend.wandTolerance; onMoved: function (v) { Backend.setBrush("tolerance", v) } }
                Label { text: "Touching only"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                Toggle { on: Backend.contiguousOn; anchors.verticalCenter: parent.verticalCenter; onToggled: function (v) { Backend.setOption("contiguous", v) } } }
            Label { visible: Backend.toolName === "fill" && Backend.personaName === "vector"; text: "Click a shape to fill it · Alt-click colours its outline"; secondary: true; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter; rightPadding: 8 }
            // gradient
            Row { visible: Backend.toolName === "gradient"; spacing: 10; anchors.verticalCenter: parent.verticalCenter
                SetPick { objectName: "gradientPick"; text: (Backend.gradients.filter(function (g) { return g.id === Backend.gradientKey })[0] || { name: "" }).name; maxWidth: 170; anchors.verticalCenter: parent.verticalCenter
                    onClicked: win.open("gradients") }
                SetChoice { each: 70; value: Backend.gradientKind; options: [["linear", "Straight"], ["radial", "Round"]]; onPicked: function (v) { Backend.setOption("gradientKind", v) } }
                Label { text: "Reverse"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                Toggle { on: Backend.gradientReversed; anchors.verticalCenter: parent.verticalCenter; onToggled: function (v) { Backend.setOption("gradientReverse", v) } }
                Slide { label: "Opacity"; value: Backend.strokeOpacity; w: 80; onMoved: function (v) { Backend.setBrush("opacity", v) } } }
            // choosing
            Row { visible: ["select", "ellipsesel", "lasso", "wand", "quick", "subject"].indexOf(Backend.toolName) >= 0; spacing: 4; anchors.verticalCenter: parent.verticalCenter
                Label { visible: Backend.toolName !== "wand"; text: "Shift adds · Alt takes away"; font.pixelSize: 11; secondary: true; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
                Seg { text: "All"; onClicked: Backend.selectAll() }
                Seg { text: "None"; enabled: Backend.hasSelection; onClicked: Backend.deselect() }
                Seg { text: "Invert"; onClicked: Backend.invertSelection() }
                Seg { text: "Feather…"; enabled: Backend.hasSelection; onClicked: win.open("feather", { v: 0.2 }) }
                Seg { text: "To New Layer"; enabled: Backend.hasSelection; onClicked: Backend.layerFromSelection(false) } }
            Label { visible: Backend.toolName === "move"; text: Backend.hasSelection ? "Drag to move what's selected · Shift keeps it straight" : "Drag to move the layer · arrow keys nudge"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; rightPadding: 8 }
            Label { visible: Backend.toolName === "picker"; text: "Click for the main colour · Alt-click for the second"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; rightPadding: 8 }
            Label { visible: Backend.toolName === "hand" || Backend.toolName === "zoom"; text: Backend.toolName === "hand" ? "Drag to look around · or hold Space with any tool" : "Click to zoom in · Alt-click to zoom out"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter; rightPadding: 8 }
            Row { visible: Backend.toolName === "crop"; spacing: 4; anchors.verticalCenter: parent.verticalCenter
                Label { visible: !Backend.cropping; text: "Drag over the part to keep"; font.pixelSize: 11; secondary: true; rightPadding: 6; anchors.verticalCenter: parent.verticalCenter }
                Seg { visible: Backend.cropping; text: "Crop"; on: true; onClicked: Backend.applyCrop() }
                Seg { visible: Backend.cropping; text: "Cancel"; onClicked: Backend.cancelCrop() } }
            // text
            Row { visible: Backend.toolName === "text"; spacing: 8; anchors.verticalCenter: parent.verticalCenter
                SetPick { text: Backend.textStyle.font || "Inter"; maxWidth: 160; anchors.verticalCenter: parent.verticalCenter
                    onClicked: win.open("fonts") }
                Slide { label: "Size"; value: Backend.textStyle.size || 72; from: 6; to: 400; scale: 1; w: 90; onMoved: function (v) { Backend.setTextStyle("size", Math.round(v)) } }
                Slide { visible: !!Backend.picked.along; label: "Along"; value: Backend.picked.pathOffset || 0; w: 70; onMoved: function (v) { Backend.setPathOffset(v) } }
                SetChoice { each: 56; value: String(Backend.textStyle.weight || 400); options: [["300", "Light"], ["400", "Plain"], ["700", "Bold"], ["900", "Black"]]
                    onPicked: function (v) { Backend.setTextStyle("weight", Number(v)) } }
                Slide { label: "Spacing"; value: ((Backend.textStyle.tracking || 0) + 20) / 120; w: 56; onMoved: function (v) { Backend.setTextStyle("tracking", Math.round(v * 120 - 20)) } }
                Slide { label: "Lines"; value: ((Backend.textStyle.leading || 1) - 0.6) / 1.9; w: 56; onMoved: function (v) { Backend.setTextStyle("leading", Math.round((0.6 + v * 1.9) * 20) / 20) } }
                Seg { icon: "alignleft"; on: Backend.textStyle.align === "left"; onClicked: Backend.setTextStyle("align", "left") }
                Seg { icon: "aligncenter"; on: Backend.textStyle.align === "center"; onClicked: Backend.setTextStyle("align", "center") }
                Seg { icon: "alignright"; on: Backend.textStyle.align === "right"; onClicked: Backend.setTextStyle("align", "right") } }
            // shapes: style of the picked ones (or of the next one)
            Row { visible: win.shapeTool; spacing: 8; anchors.verticalCenter: parent.verticalCenter
                Label { text: "Fill"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                Chip { readonly property string v: win.p.count ? win.p.fill : Backend.shapeStyle.fill; c: v || "transparent"; none: !v; anchors.verticalCenter: parent.verticalCenter
                    MouseArea { anchors.fill: parent; onClicked: { win.colourFor = "fill"; win.open("colour") } } }
                Seg { text: win.fill2 ? "" : "Gradient"; icon: win.fill2 ? "x" : ""; tip: win.fill2 ? "Plain fill" : ""; onClicked: Backend.setStyle("fill2", win.fill2 ? "" : Backend.bgColour) }
                Chip { visible: win.fill2 !== ""; c: win.fill2 || "transparent"; anchors.verticalCenter: parent.verticalCenter
                    MouseArea { anchors.fill: parent; onClicked: { win.colourFor = "fill2"; win.open("colour") } } }
                SetChoice { visible: win.fill2 !== ""; each: 34; anchors.verticalCenter: parent.verticalCenter
                    value: (win.p.count ? win.p.gkind : Backend.shapeStyle.gkind) === "radial" ? "r" : String(Math.round(win.p.count ? win.p.gangle : (Backend.shapeStyle.gangle === undefined ? 90 : Backend.shapeStyle.gangle)))
                    options: [["90", "↓"], ["0", "→"], ["45", "↘"], ["r", "◎"]]
                    onPicked: function (v) { if (v === "r") Backend.setStyle("gkind", "radial"); else { Backend.setStyle("gkind", "linear"); Backend.setStyle("gangle", Number(v)) } } }
                Label { text: "Line"; font.pixelSize: 11; secondary: true; anchors.verticalCenter: parent.verticalCenter }
                Chip { readonly property string v: win.p.count ? win.p.stroke : Backend.shapeStyle.stroke; c: v || "transparent"; none: !v; anchors.verticalCenter: parent.verticalCenter
                    MouseArea { anchors.fill: parent; onClicked: { win.colourFor = "stroke"; win.open("colour") } } }
                Slide { label: ""; value: win.p.count ? win.p.width : Backend.shapeStyle.width; from: 0; to: 40; scale: 1; unit: " px"; w: 70
                    onMoved: function (v) { Backend.setStyle("width", Math.round(v * 2) / 2) } }
                // text on a path: where along the line it starts
                Slide { visible: !!win.p.along; label: "Along"; value: win.p.pathOffset || 0; w: 70; onMoved: function (v) { Backend.setPathOffset(v) } }
                Slide { visible: Backend.toolName === "rect" || win.p.type === "rect"; label: "Round"; value: win.p.count ? win.p.radius : Backend.shapeStyle.radius; from: 0; to: 200; scale: 1; w: 60
                    onMoved: function (v) { Backend.setStyle("radius", Math.round(v)) } }
                Slide { visible: Backend.toolName === "star" || win.p.type === "star"; label: "Points"; value: win.p.count ? win.p.points : Backend.shapeStyle.points; from: 3; to: 16; scale: 1; w: 60
                    onMoved: function (v) { Backend.setStyle("points", Math.round(v)) } }
                Slide { label: "Opacity"; value: win.p.count ? win.p.opacity : Backend.shapeStyle.opacity; w: 60; onMoved: function (v) { Backend.setStyle("opacity", v) } }
                Seg { visible: win.p.count > 0; text: "Arrange"; onClicked: win.open("arrange") }
                Seg { visible: win.p.count > 1; text: "Combine"; onClicked: win.open("combine") }
                Seg { visible: Backend.penActive; text: "Done"; on: true; onClicked: Backend.finishPen() } }
        },
        // tools
        Rectangle { id: rail; visible: Backend.hasDoc; x: 12; y: 64; width: win.twoCols ? 88 : 52; height: toolCol.height + 16; radius: 18; color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
            MouseArea { anchors.fill: parent }
            Column { id: toolCol; x: 6; y: 8; spacing: 3; width: win.twoCols ? 76 : 40
                Rectangle { width: 40; height: 66; radius: 12; color: Theme.t.dark ? "#22FFFFFF" : "#14141E28"
                    Column { anchors.centerIn: parent; spacing: 2
                        Seg { anchors.verticalCenter: undefined; icon: "brush"; tip: "Pixel: paint and retouch"; on: Backend.personaName === "pixel"; onClicked: Backend.setPersona("pixel") }
                        Seg { anchors.verticalCenter: undefined; icon: "pen"; tip: "Vector: shapes and type"; on: Backend.personaName === "vector"; onClicked: Backend.setPersona("vector") } } }
                Item { width: 1; height: 4 }
                Grid { columns: win.twoCols ? 2 : 1; spacing: 3; columnSpacing: -4       // two columns when the window isn't tall enough for one
                    Repeater { model: Backend.tools
                        Seg { required property var modelData; anchors.verticalCenter: undefined; width: 40; icon: win.glyphs[modelData.id] || "edit"; tip: modelData.name + (modelData.key ? "  (" + modelData.key + ")" : ""); on: Backend.toolName === modelData.id; onClicked: Backend.setTool(modelData.id) } } }
                Item { width: 1; height: 6 }
                Item { width: 40; height: 44     // the two colours: click to change, the arrow swaps them
                    Chip { x: 14; y: 14; name: "Background colour"; c: Backend.bgColour; MouseArea { anchors.fill: parent; onClicked: { win.colourFor = "bg"; win.open("colour") } } }
                    Chip { x: 0; y: 0; name: "Paint colour"; c: Backend.fgColour; border.width: 2; border.color: Theme.t.text; MouseArea { anchors.fill: parent; onClicked: { win.colourFor = "fg"; win.open("colour") } } }
                    Pressable { x: 25; y: -3; width: 18; height: 18; radius: 5; name: "Swap the paint and background colours (X)"; onClicked: Backend.swapColours()
                        Glyph { anchors.centerIn: parent; name: "refresh"; size: 11; ink: Theme.t.text_secondary } } }
            }
        },
        // colour and layers
        Rectangle { id: side; visible: Backend.hasDoc; anchors { right: parent.right; rightMargin: 12 } y: 64; width: 288; height: parent.height - 64 - 60; radius: 18
            color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton        // a right click under the layers: new ones
                onClicked: function (m) { if (m.button === Qt.RightButton && m.y > layerList.y) { var g = mapToItem(win.contentItem, m.x, m.y); win.menuAt(g.x, g.y, "layers", false) } } }
            Column { id: sideTop; x: 14; y: 12; width: parent.width - 28; spacing: 8
                Label { text: "COLOUR"; secondary: true; font.pixelSize: 11; font.weight: Font.DemiBold }
                Flow { width: parent.width; spacing: 6
                    Repeater { model: Backend.swatches
                        Chip { required property string modelData; c: modelData; width: 22; height: 22
                            MouseArea { anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function (m) { if (m.button === Qt.RightButton) Backend.setColour("bg", modelData); else { Backend.setColour("fg", modelData); if (win.p.count && Backend.personaName === "vector") Backend.setStyle("fill", modelData) } } } } }
                    Rectangle { width: 22; height: 22; radius: 7; color: "transparent"; border.width: 1; border.color: Theme.t.islandLine
                        Glyph { anchors.centerIn: parent; name: "plus"; size: 12; ink: Theme.t.text_secondary }
                        MouseArea { anchors.fill: parent; onClicked: Backend.keepSwatch() } } }
                Item { width: 1; height: 4 }
                // the active layer's settings
                Row { width: parent.width; spacing: 8
                    Label { text: "LAYERS"; secondary: true; font.pixelSize: 11; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                    Item { width: parent.width - 60 - layerBtns.width; height: 1 }
                    Row { id: layerBtns; spacing: 0
                        Seg { icon: "plus"; tip: "New pixel layer (Ctrl+Shift+N)"; onClicked: Backend.addLayer("pixel") }
                        Seg { icon: "pen"; tip: "New vector layer"; onClicked: Backend.addLayer("vector") }
                        Seg { icon: "contrast"; tip: "New adjustment layer"; onClicked: win.open("adjust") }
                        Seg { icon: "folder"; tip: "New folder, to keep layers in (right-click a layer: Put in a Folder, Ctrl+G)"; onClicked: Backend.newFolder() }
                        Seg { objectName: "fxBtn"; icon: "sparkle"; tip: "Layer style: shadow, glow, outline…"; on: !!Backend.activeLayer.fx; onClicked: win.open("styles") }
                        Seg { icon: "layers"; tip: "Mask and more"; onClicked: win.open("layer") } } }
                Row { width: parent.width; spacing: 8; visible: Backend.activeLayer.kind !== undefined
                    SetPick { text: (Backend.blends.filter(function (b) { return b.id === Backend.activeLayer.blend })[0] || { name: "Normal" }).name; maxWidth: 110
                        onClicked: win.open("blend") }
                    SetSlider { width: parent.width - 170; anchors.verticalCenter: parent.verticalCenter; value: Backend.activeLayer.opacity || 0
                        onMoved: function (v) { Backend.setLayer(Backend.activeLayer.id, "opacity", v) } }
                    Label { text: Math.round((Backend.activeLayer.opacity || 0) * 100) + "%"; font.pixelSize: 11; font.family: Theme.t.fontMono; anchors.verticalCenter: parent.verticalCenter } }
                Column { id: curves; visible: Backend.activeLayer.adjust === "curves"; width: parent.width; spacing: 6
                    property string ch: "rgb"
                    readonly property var pts: Backend.activeLayer.params && Backend.activeLayer.params.curves && Backend.activeLayer.params.curves[ch] ? Backend.activeLayer.params.curves[ch] : [[0, 0], [1, 1]]
                    property var dragPts: null
                    property int dragging: -1
                    readonly property var shown: dragPts || pts
                    SetChoice { each: 64; value: curves.ch; options: [["rgb", "RGB"], ["r", "Red"], ["g", "Green"], ["b", "Blue"]]; onPicked: function (v) { curves.ch = v } }
                    Rectangle { width: parent.width; height: Math.min(parent.width, 220); radius: 8; color: Theme.t.dark ? "#22000000" : "#0A141E28"; border.width: 1; border.color: Theme.t.islandLine
                        Canvas { id: curveCanvas; anchors.fill: parent; anchors.margins: 8
                            property var samples: curves.visible ? Backend.curveSamples(curves.ch) : []
                            property var bars: curves.visible ? Backend.histogram(curves.ch, "in") : []     // what the curve is working on, behind it
                            Connections { target: Backend; function onChanged() { curveCanvas.samples = curves.visible ? Backend.curveSamples(curves.ch) : []; curveCanvas.bars = curves.visible ? Backend.histogram(curves.ch, "in") : []; curveCanvas.requestPaint() } }
                            onSamplesChanged: requestPaint()
                            onPaint: {
                                var c = getContext("2d"), w = width, h = height
                                c.reset()
                                if (bars.length) { c.fillStyle = Theme.t.dark ? "rgba(255,255,255,0.13)" : "rgba(0,0,0,0.11)"; c.beginPath(); c.moveTo(0, h)
                                    for (var b = 0; b < bars.length; b++) { c.lineTo(w * b / bars.length, h * (1 - bars[b] * 0.92)); c.lineTo(w * (b + 1) / bars.length, h * (1 - bars[b] * 0.92)) }
                                    c.lineTo(w, h); c.closePath(); c.fill() }
                                c.strokeStyle = Theme.t.dark ? "rgba(255,255,255,0.12)" : "rgba(0,0,0,0.12)"; c.lineWidth = 1
                                for (var i = 1; i < 4; i++) { c.beginPath(); c.moveTo(w * i / 4, 0); c.lineTo(w * i / 4, h); c.moveTo(0, h * i / 4); c.lineTo(w, h * i / 4); c.stroke() }
                                c.beginPath(); c.moveTo(0, h); c.lineTo(w, 0); c.stroke()
                                c.strokeStyle = ({ rgb: Theme.t.text, r: "#FF4D4D", g: "#3DDC6E", b: "#4D8DFF" })[curves.ch]; c.lineWidth = 2; c.beginPath()
                                for (var k = 0; k < samples.length; k++) { var x = w * k / (samples.length - 1), y = h * (1 - samples[k]); if (k === 0) c.moveTo(x, y); else c.lineTo(x, y) }
                                c.stroke()
                                c.fillStyle = "#FFFFFF"; c.strokeStyle = "#000000"; c.lineWidth = 1
                                for (var j = 0; j < curves.shown.length; j++) { c.beginPath(); c.arc(w * curves.shown[j][0], h * (1 - curves.shown[j][1]), 5, 0, Math.PI * 2); c.fill(); c.stroke() } } }
                        MouseArea { anchors.fill: parent; anchors.margins: 8
                            function at(m) { return [Math.max(0, Math.min(1, m.x / width)), Math.max(-0.2, Math.min(1.2, 1 - m.y / height))] }
                            onPressed: function (m) {
                                var p = at(m), list = curves.pts.map(function (q) { return [q[0], q[1]] }), best = -1
                                for (var i = 0; i < list.length; i++) if (Math.abs(list[i][0] - p[0]) * width < 10 && Math.abs(list[i][1] - p[1]) * height < 10) best = i
                                if (best < 0) { list.push([p[0], Math.max(0, Math.min(1, p[1]))]); list.sort(function (a, b) { return a[0] - b[0] }); best = list.findIndex(function (q) { return q[0] === p[0] }) }
                                Backend.markLayer(); curves.dragPts = list; curves.dragging = best; curveCanvas.requestPaint() }
                            onPositionChanged: function (m) {
                                if (curves.dragging < 0) return
                                var p = at(m), list = curves.dragPts.slice(), i = curves.dragging
                                var lo = i > 0 ? list[i - 1][0] + 0.01 : 0, hi = i < list.length - 1 ? list[i + 1][0] - 0.01 : 1
                                list[i] = [Math.max(lo, Math.min(hi, p[0])), p[1]]
                                curves.dragPts = list; curveCanvas.requestPaint(); push.restart() }
                            onReleased: function (m) {
                                var list = curves.dragPts.slice(), i = curves.dragging, p = at(m)
                                if (i > 0 && i < list.length - 1 && (p[1] < -0.1 || p[1] > 1.1)) list.splice(i, 1)          // dragged off: the point goes
                                list = list.map(function (q) { return [q[0], Math.max(0, Math.min(1, q[1]))] })
                                Backend.setCurve(curves.ch, list); curves.dragPts = null; curves.dragging = -1 }
                            Timer { id: push; interval: 100; onTriggered: if (curves.dragPts) Backend.setCurve(curves.ch, curves.dragPts.map(function (q) { return [q[0], Math.max(0, Math.min(1, q[1]))] })) } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 10; text: "Click to add a point, drag to bend, drag a point off the square to remove it." } }
                Column { objectName: "smartFilters"; visible: Backend.activeLayer.kind === "smart"; width: parent.width; spacing: 4
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 10
                        text: (Backend.activeLayer.sfilters || []).length ? "SMART FILTERS · from the original, in order" : "Smart object: transform it as often as you like, it's drawn from the original. Filters on it stay changeable." }
                    Repeater { model: Backend.activeLayer.sfilters || []
                        Row { required property var modelData; required property int index; width: parent.width; spacing: 6
                            Pressable { width: 14; height: 22; radius: 6; color: "transparent"; anchors.verticalCenter: parent.verticalCenter; name: (modelData.on ? "Hide " : "Show ") + modelData.name
                                onClicked: Backend.toggleSmartFilter(index); onDoubleClicked: clicked()
                                Glyph { anchors.centerIn: parent; name: "eye"; size: 14; ink: modelData.on ? Theme.t.icon : Theme.t.text_tertiary; opacity: modelData.on ? 1 : 0.4 } }
                            Label { text: modelData.name; font.pixelSize: 11; width: 76; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
                            SetSlider { width: parent.width - 126; anchors.verticalCenter: parent.verticalCenter; value: modelData.amount
                                onMoved: function (v) { smartTick.k = index; smartTick.v = v; smartTick.restart() } }
                            Pressable { width: 12; height: 22; radius: 6; color: "transparent"; anchors.verticalCenter: parent.verticalCenter; name: "Remove " + modelData.name
                                onClicked: Backend.removeSmartFilter(index)
                                Glyph { anchors.centerIn: parent; name: "x"; size: 12; ink: Theme.t.text_secondary } } } }
                    Timer { id: smartTick; interval: 120; property int k: -1; property real v: 0; onTriggered: Backend.setSmartFilter(k, v) } }
                Column { visible: Backend.activeLayer.kind === "adjust"; width: parent.width; spacing: 4
                    // the picture's tones as this adjustment leaves them: where the shadows and highlights have gone, as you drag
                    Rectangle { objectName: "toneBars"; visible: Backend.activeLayer.adjust !== "curves"; width: parent.width; height: 52; radius: 8; color: Theme.t.dark ? "#22000000" : "#0A141E28"; border.width: 1; border.color: Theme.t.islandLine
                        Canvas { id: toneCanvas; anchors.fill: parent; anchors.margins: 6
                            property var bars: parent.visible && Backend.activeLayer.kind === "adjust" ? Backend.histogram("rgb", "out") : []
                            Connections { target: Backend; function onChanged() { toneCanvas.bars = toneCanvas.parent.visible && Backend.activeLayer.kind === "adjust" ? Backend.histogram("rgb", "out") : []; toneCanvas.requestPaint() } }
                            onBarsChanged: requestPaint()
                            onPaint: { var c = getContext("2d"), w = width, h = height; c.reset(); if (!bars.length) return
                                c.fillStyle = Theme.t.dark ? "rgba(255,255,255,0.55)" : "rgba(0,0,0,0.5)"; c.beginPath(); c.moveTo(0, h)
                                for (var b = 0; b < bars.length; b++) { c.lineTo(w * b / bars.length, h * (1 - bars[b])); c.lineTo(w * (b + 1) / bars.length, h * (1 - bars[b])) }
                                c.lineTo(w, h); c.closePath(); c.fill() } } }
                    Repeater { model: Backend.activeLayer.paramList || []
                        Row { required property var modelData; width: parent.width; spacing: 8
                            Label { text: modelData.name; font.pixelSize: 11; width: 80; anchors.verticalCenter: parent.verticalCenter }
                            SetSlider { width: parent.width - 88; anchors.verticalCenter: parent.verticalCenter
                                readonly property bool unit: ["black", "white"].indexOf(modelData.id) >= 0
                                value: unit ? (Backend.activeLayer.params[modelData.id] || 0) : ((Backend.activeLayer.params[modelData.id] || 0) + 1) / 2
                                onMoved: function (v) { Backend.setAdjust(modelData.id, unit ? v : v * 2 - 1) } } } }
                    Row { visible: Backend.activeLayer.adjust === "gradmap"; spacing: 8; height: 26
                        Rectangle { width: 70; height: 18; radius: 9; anchors.verticalCenter: parent.verticalCenter; border.width: 1; border.color: Theme.t.islandLine
                            gradient: Gradient { orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: (Backend.activeLayer.params || {}).from || "#1A1A2E" }
                                GradientStop { position: 1; color: (Backend.activeLayer.params || {}).to || "#F5E6C8" } } }
                        Seg { text: "Use my colours"; onClicked: Backend.gradientColours("mine") }
                        Seg { icon: "flip"; tip: "Turn it round"; onClicked: Backend.gradientColours("swap") } } }
            }
            ListView { id: layerList; x: 8; y: sideTop.y + sideTop.height + 8; width: parent.width - 16; height: parent.height - y - 10; clip: true; spacing: 2
                boundsBehavior: Flickable.StopAtBounds; model: Backend.layers; interactive: dragFrom < 0
                property int dragFrom: -1; property int dropAt: -1
                delegate: Pressable { id: row; required property var modelData; required property int index; width: layerList.width; height: modelData.kind === "group" ? 40 : 50; radius: 11
                    readonly property real indent: Math.min(4, modelData.depth || 0) * 14 + (modelData.clip ? 12 : 0)
                    color: modelData.active ? Qt.alpha(Theme.t.accent, 0.2) : (hovered ? Theme.t.hover : "transparent")
                    onClicked: Backend.pickLayer(modelData.id)
                    onDoubleClicked: modelData.kind === "group" ? Backend.toggleOpen(modelData.id) : win.open("rename", { id: modelData.id, name: modelData.name })
                    MouseArea { anchors.fill: parent; acceptedButtons: Qt.RightButton; z: -1          // its menu: rename, duplicate, delete, folders…
                        onClicked: function (m) { Backend.pickLayer(row.modelData.id); var g = mapToItem(win.contentItem, m.x, m.y); win.menuAt(g.x, g.y, "layer", false) } }
                    Rectangle { visible: row.indent > 0 && !modelData.clip; x: row.indent - 4; y: 4; width: 2; height: parent.height - 8; radius: 1; color: Theme.t.islandLine }
                    Text { visible: !!modelData.clip; x: row.indent - 11; anchors.verticalCenter: parent.verticalCenter; text: "↳"; font.pixelSize: 13; color: Theme.t.accent }
                    // (real buttons, for the keyboard and the screen reader, saying what they are and whether they're on)
                    Pressable { x: 3 + row.indent; anchors.verticalCenter: parent.verticalCenter; width: 25; height: 25; radius: 7
                        name: (modelData.visible ? "Hide " : "Show ") + modelData.name; Accessible.checkable: true; Accessible.checked: !!modelData.visible
                        onClicked: Backend.setLayer(modelData.id, "visible", !modelData.visible)
                        Glyph { anchors.centerIn: parent; name: "eye"; size: 15; ink: modelData.visible ? Theme.t.icon : Theme.t.text_tertiary; opacity: modelData.visible ? 1 : 0.4 } }
                    Rectangle { id: thumb; x: 32 + row.indent; width: modelData.kind === "group" ? 36 : 48; height: modelData.kind === "group" ? 28 : 36; radius: 6; anchors.verticalCenter: parent.verticalCenter; clip: true
                        color: Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                        Image { anchors.fill: parent; anchors.margins: 1; visible: modelData.kind !== "adjust" && modelData.kind !== "group"; source: "image://easel/layer/" + modelData.id + "/" + modelData.v; fillMode: Image.PreserveAspectCrop; cache: false; asynchronous: true }
                        Glyph { visible: modelData.kind === "adjust" || modelData.kind === "group"; anchors.centerIn: parent; name: modelData.kind === "group" ? "folder" : "contrast"; size: 16; ink: Theme.t.accent }
                        Rectangle { visible: modelData.kind === "smart"; anchors { right: parent.right; bottom: parent.bottom; margins: 2 } width: 12; height: 12; radius: 3; color: Theme.t.accent
                            Glyph { anchors.centerIn: parent; name: "layers"; size: 8; ink: Theme.t.onAccent } } }
                    Rectangle { visible: modelData.hasMask; x: 84 + row.indent; width: 28; height: 36; radius: 6; anchors.verticalCenter: parent.verticalCenter; clip: true; color: "#000000"
                        border.width: Backend.maskEditing && modelData.active ? 2 : 1; border.color: Backend.maskEditing && modelData.active ? Theme.t.accent : Theme.t.islandLine
                        Image { anchors.fill: parent; anchors.margins: 1; source: "image://easel/mask/" + modelData.id + "/" + modelData.v; fillMode: Image.PreserveAspectCrop; cache: false; asynchronous: true }
                        Pressable { anchors.fill: parent; color: "transparent"; name: "Paint on the mask of " + modelData.name; onClicked: { Backend.selectLayer(modelData.id); Backend.editMask(true) } } }
                    Column { x: (modelData.hasMask ? 120 : modelData.kind === "group" ? 76 : 88) + row.indent; width: parent.width - x - 44; anchors.verticalCenter: parent.verticalCenter
                        Row { width: parent.width; spacing: 4
                            Pressable { visible: modelData.kind === "group"; width: 14; height: 16; radius: 4; name: (modelData.open ? "Fold " : "Unfold ") + modelData.name
                                onClicked: Backend.toggleOpen(modelData.id)
                                Text { anchors.centerIn: parent; text: modelData.open ? "▾" : "▸"; color: Theme.t.text_secondary; font.pixelSize: 12 } }
                            Label { width: parent.width - (modelData.fx ? 20 : 0) - (modelData.lockAlpha ? 16 : 0) - (modelData.kind === "group" ? 14 : 0); text: modelData.name; elide: Text.ElideRight; font.pixelSize: 12
                                font.weight: modelData.active || modelData.kind === "group" ? Font.DemiBold : Font.Normal }
                            Text { visible: modelData.fx; text: "fx"; font.pixelSize: 10; font.italic: true; font.bold: true; color: Theme.t.accent }
                            Text { visible: !!modelData.lockAlpha; text: "▦"; font.pixelSize: 10; color: Theme.t.accent } }
                        Label { width: parent.width; elide: Text.ElideRight; font.pixelSize: 10; secondary: true
                            text: (modelData.kind === "vector" ? modelData.shapes + (modelData.shapes === 1 ? " shape" : " shapes") : modelData.kind === "adjust" ? "Adjustment"
                                   : modelData.kind === "group" ? (modelData.count === 1 ? "1 layer" : modelData.count + " layers") : modelData.kind === "smart" ? "Smart object" + (modelData.filters ? " · " + modelData.filters + (modelData.filters === 1 ? " filter" : " filters") : "") : "Pixels")
                                  + (modelData.blend !== "normal" ? " · " + modelData.blend : "") + (modelData.opacity < 1 ? " · " + Math.round(modelData.opacity * 100) + "%" : "") } }
                    // up, lock and down: always there (faint until the pointer's over the row), not only on hover
                    Column { anchors { right: parent.right; rightMargin: 2; verticalCenter: parent.verticalCenter } opacity: parent.hovered || modelData.locked || activeFocus ? 1 : 0.35
                        Pressable { width: 18; height: modelData.kind === "group" ? 12 : 16; radius: 4; visible: !modelData.locked && index > 0; name: "Move " + modelData.name + " up"; onClicked: Backend.moveLayer(modelData.id, 1)
                            Glyph { anchors.centerIn: parent; name: "up"; size: 12; ink: Theme.t.text_secondary } }
                        Pressable { width: 18; height: modelData.kind === "group" ? 12 : 16; radius: 4; name: "Lock " + modelData.name; Accessible.checkable: true; Accessible.checked: !!modelData.locked
                            onClicked: Backend.setLayer(modelData.id, "locked", !modelData.locked)
                            Glyph { anchors.centerIn: parent; name: "lock"; size: 12; ink: modelData.locked ? Theme.t.accent : Theme.t.text_secondary } }
                        Pressable { width: 18; height: modelData.kind === "group" ? 12 : 16; radius: 4; visible: !modelData.locked && index < layerList.count - 1; name: "Move " + modelData.name + " down"; onClicked: Backend.moveLayer(modelData.id, -1)
                            Glyph { anchors.centerIn: parent; name: "down"; size: 12; ink: Theme.t.text_secondary } } }
                    // dragged up or down the list: dropped on another layer it takes that one's place, on a group it goes in
                    DragHandler { id: rowDrag; target: null; xAxis.enabled: false; enabled: !modelData.locked
                        onActiveChanged: {
                            if (active) { layerList.dragFrom = row.index; return }
                            var p = row.mapToItem(layerList.contentItem, 10, centroid.position.y), at = layerList.indexAt(10, p.y)
                            layerList.dragFrom = -1; layerList.dropAt = -1
                            if (at >= 0 && at !== row.index) Backend.dropLayer(row.modelData.id, Backend.layers[at].id) }
                        onCentroidChanged: if (active) { var p = row.mapToItem(layerList.contentItem, 10, centroid.position.y); layerList.dropAt = layerList.indexAt(10, p.y) } }
                    Rectangle { visible: layerList.dropAt === row.index && layerList.dragFrom !== row.index; anchors.fill: parent; radius: 11; color: "transparent"; border.width: 2; border.color: Theme.t.accent } } }
        },
        // proofing: what for, how, and the gamut warning (beside the layers, so the picture stays in view)
        Rectangle { id: proofIsland; visible: Backend.hasDoc && Backend.colour.proofing && win.proofOpen; z: 5
            anchors { right: side.left; rightMargin: 12 } y: 64; width: 280; height: Math.min(parent.height - 140, proofCol.height + 28); radius: 18
            color: win.islandColor; border.width: 1; border.color: Theme.t.islandLine
            MouseArea { anchors.fill: parent }
            Column { id: proofCol; x: 14; y: 14; width: parent.width - 28; spacing: 10
                Item { width: parent.width; height: 26
                    Label { text: "PROOF COLOURS"; secondary: true; font.pixelSize: 10; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                    Row { anchors.right: parent.right; spacing: 4
                        Seg { text: "Hide"; onClicked: win.proofOpen = false }
                        Seg { text: "Stop"; primary: true; onClicked: { Backend.setProof("on", false); win.proofOpen = false } } } }
                Label { text: "Proof for"; secondary: true; font.pixelSize: 11 }
                ListView { id: proofList; width: parent.width; height: Math.min(contentHeight, 190); clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 1
                    model: Backend.proofChoices
                    delegate: Pressable { required property var modelData; width: proofList.width; height: 30; radius: 8
                        readonly property bool chosen: modelData.id === Backend.colour.proofProfile
                        color: chosen ? Qt.alpha(Theme.t.text, 0.12) : hovered ? Theme.t.hover : "transparent"
                        onClicked: Backend.setProof("profile", modelData.id)
                        Label { x: 10; width: parent.width - 70; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12; font.weight: parent.chosen ? Font.DemiBold : Font.Normal }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.kind; font.pixelSize: 10; secondary: true } } }
                Label { visible: !Backend.colour.printProfiles; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                    text: "No print profiles are installed. Ask your print shop for theirs and add it from Image › Colour Profile." }
                Label { text: "Intent"; secondary: true; font.pixelSize: 11 }
                Flow { width: parent.width; spacing: 4
                    Repeater { model: Backend.proofIntents
                        Seg { required property var modelData; text: modelData.name; on: Backend.colour.intent === modelData.id; onClicked: Backend.setProof("intent", modelData.id) } } }
                Item { width: parent.width; height: 34
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        Label { text: "Show colours it can't make"; font.pixelSize: 12 }
                        Label { text: "Gamut warning · Ctrl+Shift+Y"; font.pixelSize: 10; secondary: true } }
                    Toggle { anchors { right: parent.right; verticalCenter: parent.verticalCenter } on: !!Backend.colour.gamut; onToggled: function (v) { Backend.setProof("gamut", v) } } }
                Item { width: parent.width; height: 34
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        Label { text: "Simulate paper and ink"; font.pixelSize: 12 }
                        Label { text: "The paper's white, the ink's black"; font.pixelSize: 10; secondary: true } }
                    Toggle { anchors { right: parent.right; verticalCenter: parent.verticalCenter } on: !!Backend.colour.paper; onToggled: function (v) { Backend.setProof("paper", v) } } } } },
        // what's where
        Island { visible: Backend.hasDoc; x: rail.x + rail.width + 12; anchors { bottom: parent.bottom; bottomMargin: 14 }
            Seg { text: "−"; tip: "Zoom out (Ctrl+−)"; onClicked: view.setZoom(view.zoom / 1.25) }
            Label { text: Math.round(view.zoom * 100) + "%"; font.pixelSize: 12; font.family: Theme.t.fontMono; width: 46; horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter
                MouseArea { anchors.fill: parent; onClicked: view.actualSize() } }
            Seg { text: "+"; tip: "Zoom in (Ctrl++)"; onClicked: view.setZoom(view.zoom * 1.25) }
            Seg { icon: "expand"; tip: "Fit (Ctrl+0)"; onClicked: view.fit() }
            IslandGap {}
            Label { text: Backend.docW + " × " + Backend.docH + " px · " + Backend.colour.profile + " · " + Backend.colour.bits + "-bit"; font.pixelSize: 11; secondary: true; leftPadding: 4; anchors.verticalCenter: parent.verticalCenter
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: win.act("profile") } }
            Seg { text: Backend.colour.proofing ? "Proof: " + Backend.colour.proofName : "Proof Colours"; on: !!Backend.colour.proofing; tip: "Ctrl+Y"; tipAbove: true
                onClicked: { if (!Backend.colour.proofing) Backend.setProof("on", true); win.proofOpen = !win.proofOpen || !Backend.colour.proofing } }
            Label { visible: Backend.cursorText !== ""; text: "·  " + Backend.cursorText; font.pixelSize: 11; font.family: Theme.t.fontMono; secondary: true; anchors.verticalCenter: parent.verticalCenter }
            Seg { visible: Backend.maskEditing; text: "Painting the mask · white shows, black hides"; on: true; onClicked: Backend.editMask(false) }
            Item { width: 6; height: 1 }
        },
        // typing
        Rectangle { visible: win.textOpen; anchors.horizontalCenter: parent.horizontalCenter; anchors { bottom: parent.bottom; bottomMargin: 14 } width: 520; height: 130; radius: 18
            color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine
            Label { x: 16; y: 12; text: "Type here · the text appears on the picture as you type"; secondary: true; font.pixelSize: 11 }
            TextBox { id: textBox; x: 14; y: 34; width: parent.width - 120; lines: 3; onEdited: Backend.setText(many) }
            Btn { anchors { right: parent.right; rightMargin: 14; bottom: parent.bottom; bottomMargin: 14 } text: "Done"; primary: true; onClicked: { win.textOpen = false; Backend.doneText(); view.forceActiveFocus() } } },   // (the tool keys work again)
        Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: win.textOpen ? 160 : 70 } },
        // (sheets and the folder veil float above the islands, so nothing behind them can be clicked while they're open)
        // ---------------------------------------------------------------- sheets
        Item { anchors.fill: parent; z: 40; visible: win.sheet !== "" && !(win.sheet === "new" && !Backend.hasDoc)
            Rectangle { anchors.fill: parent; radius: win.r; color: win.sheet === "styles" || win.sheet === "history" || win.sheet === "filter" || win.sheet === "range" ? "transparent" : Theme.t.scrim   // styles, history, a filter or colour range being tried: the picture stays in view
                MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onClicked: win.sheet = "" } }
            Rectangle { id: card; radius: 20
                x: kind === "styles" || kind === "history" || kind === "filter" || kind === "range" ? parent.width - width - 312 : (parent.width - width) / 2; y: kind === "styles" || kind === "history" ? 64 : kind === "filter" || kind === "range" ? parent.height - height - 28 : (parent.height - height) / 2; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                readonly property string kind: win.sheet
                readonly property bool browsing: kind === "open" || kind === "save" || kind === "export" || kind === "merge" || kind === "batch"
                width: browsing ? 620 : kind === "colour" ? 340 : kind === "new" ? 640 : kind === "styles" ? 460 : ["history", "brushes", "gradients", "blend", "fonts", "adjust", "layer", "arrange", "combine"].indexOf(kind) >= 0 ? 360 : 440
                height: browsing ? Math.min(win.height - 80, 560) : kind === "actions" ? Math.min(win.height - 80, 130 + Math.max(1, Backend.actions.length) * 70) : kind === "styles" ? Math.min(win.height - 130, 620) : kind === "history" ? Math.min(win.height - 130, histList.contentHeight + 156) : kind === "colour" ? 400 : kind === "new" ? 300 : kind === "fonts" || kind === "blend" ? Math.min(win.height - 100, 520)
                      : ["brushes", "gradients", "adjust", "layer", "arrange", "combine"].indexOf(kind) >= 0 ? Math.min(win.height - 70, sheetList.contentHeight + 110) : kind === "canvas" ? 300 : kind === "profile" ? Math.min(win.height - 80, 520) : kind === "gradedit" ? 400 : kind === "range" ? 306 : kind === "strokesel" ? 264 : 220
                MouseArea { anchors.fill: parent }
                Label { x: 24; y: 20; font.pixelSize: 17; font.weight: Font.DemiBold
                    text: ({ new: "New picture", custom: "New picture", open: "Open a picture", save: "Save as an Easel picture", export: "Export", colour: ({ fg: "Main colour", bg: "Second colour", fill: "Fill", fill2: "Gradient's second colour", stroke: "Line" })[win.colourFor],
                             canvas: "Canvas size", imagesize: "Image size", filter: (Backend.filters.filter(function (f) { return f.id === win.sheetData.id })[0] || { name: "" }).name, feather: "Feather the selection", strokesel: "Outline the selection", smoothsel: "Smooth the selection", refinesel: "Refine the selection's edge", range: "Select by colour or tone", gradedit: "Make a gradient", bordersel: "Select a border", gradients: "Gradient",
                             grow: "Grow or shrink the selection", rename: "Rename the layer", brushes: "Brushes", blend: "Blend mode", fonts: "Font", adjust: "New adjustment layer",
                             layer: "Layer", arrange: "Arrange", combine: "Combine shapes", history: "History", actions: "Actions", keepaction: "Keep the recording as an action",
                             merge: "Merge photos", batch: "Play “" + (win.sheetData.name || "") + "” on a folder", styles: "Layer style · " + (Backend.activeLayer.name || ""), profile: "Colour profile",
                             discard: "Discard the changes to “" + Backend.docName + "”?" })[card.kind] || "" }
                Label { visible: card.kind === "discard"; x: 24; y: 56; width: parent.width - 48; wrapMode: Text.WordWrap; secondary: true
                    text: "It has changes that aren't saved. Save first to keep them, or carry on without them." }
                // --- lists: brushes, blend modes, fonts, adjustments, layer actions, arranging, combining
                ListView { id: sheetList; visible: ["brushes", "gradients", "blend", "fonts", "adjust", "layer", "arrange", "combine"].indexOf(card.kind) >= 0; x: 12; y: 56; width: parent.width - 24; height: parent.height - 120; clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: card.kind === "gradients" ? Backend.gradients.map(function (g) { return { id: g.id, label: g.name, mine: g.mine } })
                         : card.kind === "brushes" ? Backend.brushes.map(function (b) { return { id: b.id, label: b.name, mine: /^my[0-9a-f]{8}$/.test(b.id) } })
                         : card.kind === "blend" ? Backend.blends.map(function (b) { return { id: b.id, label: b.name } })
                         : card.kind === "fonts" ? Backend.fonts.map(function (f) { return { id: f, label: f, font: f } })
                         : card.kind === "adjust" ? Backend.adjustments.map(function (a) { return { id: a.id, label: a.name } })
                         : card.kind === "layer" ? [{ id: "mask:reveal", label: "Add a mask (shows all)" }, { id: "mask:hide", label: "Add a mask (hides all)" }, { id: "mask:selection", label: "Add a mask from the selection" },
                                                    { id: "editmask", label: "Paint on the mask" }, { id: "applymask", label: "Apply the mask" }, { id: "deletemask", label: "Delete the mask" },
                                                    { id: "styles", label: "Layer style: shadow, glow, outline…" }, { id: "group", label: "Put in a group (Ctrl+G)" }, { id: "ungroup", label: "Ungroup (Ctrl+Shift+G)" },
                                                    { id: "clip", label: Backend.activeLayer.clip ? "Release from the layer below (Ctrl+Alt+G)" : "Clip to the layer below (Ctrl+Alt+G)" },
                                                    { id: "lockalpha", label: Backend.activeLayer.lockAlpha ? "Unlock transparency" : "Lock transparency: paint only where there's paint" },
                                                    { id: "smart", label: "Convert to a smart object" },
                                                    { id: "duplicate", label: "Duplicate the layer" }, { id: "merge", label: "Merge down (a group: into one layer)" }, { id: "rasterise", label: "Rasterise (shapes, smart objects to pixels)" }, { id: "delete", label: "Delete the layer" }]
                         : card.kind === "arrange" ? [{ id: "front", label: "Bring to front" }, { id: "forward", label: "Bring forward" }, { id: "backward", label: "Send backward" }, { id: "back", label: "Send to back" },
                                                      { id: "a:left", label: "Align left" }, { id: "a:hcenter", label: "Align centres across" }, { id: "a:right", label: "Align right" },
                                                      { id: "a:top", label: "Align top" }, { id: "a:vcenter", label: "Align middles" }, { id: "a:bottom", label: "Align bottom" },
                                                      { id: "outline", label: "Convert to Outlines (edit the points)" },
                                                      { id: "onpath", label: "Put the Type on the Line (pick both)" }, { id: "offpath", label: "Take the Type off its Line" }, { id: "del", label: "Delete" }]
                         : card.kind === "combine" ? [{ id: "union", label: "Unite: one shape from all" }, { id: "subtract", label: "Subtract: cut the others out of the bottom one" },
                                                      { id: "intersect", label: "Intersect: only where they overlap" }, { id: "exclude", label: "Exclude: everything but the overlap" }] : []
                    delegate: Pressable { required property var modelData; width: sheetList.width; height: 38; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: win.pickFromList(card.kind, modelData.id)
                        Label { x: 12; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; font.family: modelData.font || Theme.t.font; font.pixelSize: 13 }
                        Pressable { visible: modelData.mine === true; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; width: fgL.width + 20; height: 26; radius: 8   // a brush of your own can be forgotten
                            color: hovered ? Theme.t.hover : "transparent"; onClicked: card.kind === "gradients" ? Backend.forgetGradient(modelData.id) : Backend.forgetBrush(modelData.id)
                            Label { id: fgL; anchors.centerIn: parent; text: "Forget"; secondary: true; font.pixelSize: 11 } }
                        Pressable { visible: modelData.mine === true && card.kind === "gradients"; anchors.right: parent.right; anchors.rightMargin: fgL.width + 34; anchors.verticalCenter: parent.verticalCenter; width: edL.width + 20; height: 26; radius: 8
                            color: hovered ? Theme.t.hover : "transparent"; onClicked: win.open("gradedit", { stops: Backend.gradientStops(modelData.id), sel: 0, key: modelData.id })
                            Label { id: edL; anchors.centerIn: parent; text: "Change"; secondary: true; font.pixelSize: 11 } } } }
                Btn { visible: card.kind === "gradients"; anchors { left: parent.left; leftMargin: 20; bottom: parent.bottom; bottomMargin: 18 } text: "New from This…"
                    onClicked: win.open("gradedit", { stops: Backend.gradientStops(Backend.gradientKey), sel: 0, key: "" }) }
                // --- the picture's colour profile: convert to another (colours kept) or assign one (numbers kept)
                Item { id: prof; visible: card.kind === "profile"; x: 24; y: 58; width: parent.width - 48; height: parent.height - 76
                    readonly property bool converting: (win.sheetData.how || "convert") === "convert"
                    Column { width: parent.width; spacing: 10
                        Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12; secondary: true
                            text: "This picture is " + Backend.colour.profile + " · 8 bits a channel. " + (prof.converting ? "Convert keeps the colours as they look and changes the numbers." : "Assign keeps the numbers, so the colours look different: for a picture that came with the wrong profile, or none.") }
                        Row { spacing: 6
                            Seg { text: "Convert"; on: prof.converting; onClicked: win.sheetData = { how: "convert" } }
                            Seg { text: "Assign"; on: !prof.converting; onClicked: win.sheetData = { how: "assign" } } } }
                    ListView { id: profList; y: 92; width: parent.width; height: parent.height - 140; clip: true; boundsBehavior: Flickable.StopAtBounds; spacing: 2
                        model: Backend.profileChoices
                        delegate: Pressable { required property var modelData; width: profList.width; height: 44; radius: 10
                            readonly property bool current: modelData.name === Backend.colour.profile
                            color: current ? Theme.t.group : hovered ? Theme.t.hover : "transparent"
                            onClicked: { Backend.setDocProfile(modelData.id, prof.converting); win.sheet = "" }
                            Column { x: 12; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                                Label { text: modelData.name + (parent.parent.current ? "  ·  this picture" : ""); font.pixelSize: 13; font.weight: parent.parent.current ? Font.DemiBold : Font.Normal }
                                Label { visible: modelData.note !== ""; text: modelData.note; font.pixelSize: 11; secondary: true } } } }
                    Btn { anchors { left: parent.left; bottom: parent.bottom } text: "Add a Profile…"
                        onClicked: Picker.open("Add a colour profile", [["Colour profiles", "*.icc *.icm *.ICC *.ICM"]], function (p) { if (p.length) Backend.addProfile(p[0]) }) } }
                // --- making a gradient: a bar of the colours, a marker under it for each; click the bar to add the front colour
                Item { id: ged; visible: card.kind === "gradedit"; x: 24; y: 62; width: parent.width - 48; height: 260
                    readonly property var stops: card.kind === "gradedit" && win.sheetData.stops ? win.sheetData.stops : []
                    readonly property int sel: Math.min(stops.length - 1, win.sheetData.sel || 0)
                    // a colour as [r, g, b, a] and back ("#RRGGBB" or "#AARRGGBB", as Qt writes them)
                    function parts(col) { var h = String(col).replace("#", ""); if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2]
                        var a = h.length === 8 ? parseInt(h.substr(0, 2), 16) : 255; if (h.length === 8) h = h.substr(2)
                        return [parseInt(h.substr(0, 2), 16) || 0, parseInt(h.substr(2, 2), 16) || 0, parseInt(h.substr(4, 2), 16) || 0, a] }
                    function hex2(v) { var t = Math.max(0, Math.min(255, Math.round(v))).toString(16); return t.length < 2 ? "0" + t : t }
                    function join(p) { return "#" + (p[3] < 255 ? hex2(p[3]) : "") + hex2(p[0]) + hex2(p[1]) + hex2(p[2]) }
                    function sorted() { return stops.map(function (s, i) { return { at: s.at, colour: s.colour, mid: s.mid === undefined ? 0.5 : s.mid, i: i } }).sort(function (a, b) { return a.at - b.at || a.i - b.i }) }
                    function at(list, x) {                                  // the colour at x along the bar, as the picture will have it
                        if (!list.length) return "#000000"
                        if (x <= list[0].at) { var f = parts(list[0].colour); return Qt.rgba(f[0] / 255, f[1] / 255, f[2] / 255, f[3] / 255) }
                        for (var i = 0; i + 1 < list.length; i++) if (x <= list[i + 1].at) {
                            var a = parts(list[i].colour), b = parts(list[i + 1].colour), span = list[i + 1].at - list[i].at, t = span > 0 ? (x - list[i].at) / span : 1
                            var m = list[i].mid; t = t * (1 - m) / Math.max(1e-9, t * (1 - m) + (1 - t) * m)
                            return Qt.rgba((a[0] + (b[0] - a[0]) * t) / 255, (a[1] + (b[1] - a[1]) * t) / 255, (a[2] + (b[2] - a[2]) * t) / 255, (a[3] + (b[3] - a[3]) * t) / 255) }
                        var l = parts(list[list.length - 1].colour); return Qt.rgba(l[0] / 255, l[1] / 255, l[2] / 255, l[3] / 255) }
                    readonly property var cur: stops[sel] || ({ at: 0, colour: "#000000", mid: 0.5 })
                    readonly property bool lastOne: stops.length > 0 && stops.every(function (s) { return s.at <= cur.at })
                    function change(k, v) { var list = stops.slice(), s = list[sel]; list[sel] = { at: s.at, colour: k === "colour" ? v : s.colour, mid: k === "mid" ? v : (s.mid === undefined ? 0.5 : s.mid) }; put(list, sel) }
                    function put(list, sel) { win.sheetData = { stops: list, sel: sel, key: win.sheetData.key || "" }; bar.requestPaint() }   // (a new object each time: the same one put back tells nobody)
                    onStopsChanged: bar.requestPaint()
                    Rectangle { width: parent.width; height: 48; radius: 10; color: "#FFFFFF"; clip: true; border.width: 1; border.color: Theme.t.islandLine
                        Canvas { id: bar; anchors.fill: parent; anchors.margins: 1
                            onPaint: { var c = getContext("2d"); c.clearRect(0, 0, width, height)
                                for (var y = 0; y < height; y += 8) for (var x = 0; x < width; x += 8) { c.fillStyle = ((x + y) / 8) % 2 ? "#D8D8D8" : "#FFFFFF"; c.fillRect(x, y, 8, 8) }
                                if (ged.stops.length < 2) return
                                var list = ged.sorted()
                                for (var px = 0; px < width; px += 2) { c.fillStyle = ged.at(list, (px + 1) / width); c.fillRect(px, 0, 2, height) } } }
                        MouseArea { anchors.fill: parent; enabled: ged.stops.length < 32
                            onClicked: function (m) { var list = ged.stops.slice(); list.push({ at: Math.max(0, Math.min(1, m.x / width)), colour: Backend.fgColour, mid: 0.5 }); ged.put(list, list.length - 1) } } }
                    Repeater { model: ged.stops.length
                        Rectangle { required property int index; readonly property var st: ged.stops[index] || ({ at: 0, colour: "#000000" })
                            x: st.at * (ged.width - 2) - 9; y: 54; width: 20; height: 20; radius: 10; color: Qt.rgba(ged.parts(st.colour)[0] / 255, ged.parts(st.colour)[1] / 255, ged.parts(st.colour)[2] / 255, 1); border.width: ged.sel === index ? 3 : 1; border.color: ged.sel === index ? Theme.t.accent : Theme.t.text
                            MouseArea { anchors.fill: parent; anchors.margins: -4; preventStealing: true
                                onPressed: ged.put(ged.stops, index)
                                onPositionChanged: function (m) { if (!pressed) return
                                    var at = Math.max(0, Math.min(1, (parent.x + 9 + m.x - width / 2 + 4) / (ged.width - 2))), list = ged.stops.slice()
                                    list[index] = { at: at, colour: list[index].colour, mid: list[index].mid === undefined ? 0.5 : list[index].mid }; ged.put(list, index) } } } }
                    Row { y: 92; spacing: 8
                        Btn { text: "Use the Front Colour"; onClicked: { var p = ged.parts(Backend.fgColour); p[3] = ged.parts(ged.cur.colour)[3]; ged.change("colour", ged.join(p)) } }
                        Btn { text: "Remove"; enabled: ged.stops.length > 2; opacity: enabled ? 1 : 0.4; onClicked: { var list = ged.stops.slice(); list.splice(ged.sel, 1); ged.put(list, Math.max(0, ged.sel - 1)) } }
                        Btn { text: "Turn Round"; onClicked: { var list = ged.sorted(), out = []
                            for (var i = list.length - 1; i >= 0; i--) out.push({ at: 1 - list[i].at, colour: list[i].colour, mid: i > 0 ? 1 - list[i - 1].mid : 0.5 })
                            ged.put(out, 0) } } }
                    Row { y: 136; spacing: 10                                   // how see-through the ringed colour is
                        Label { text: "Opacity"; width: 64; anchors.verticalCenter: parent.verticalCenter }
                        SetSlider { width: 240; value: ged.parts(ged.cur.colour)[3] / 255; onMoved: function (v) { var p = ged.parts(ged.cur.colour); p[3] = Math.round(v * 255); ged.change("colour", ged.join(p)) } }
                        Label { text: Math.round(ged.parts(ged.cur.colour)[3] / 2.55) + "%"; font.family: Theme.t.fontMono; anchors.verticalCenter: parent.verticalCenter } }
                    Row { y: 172; spacing: 10; opacity: ged.lastOne ? 0.4 : 1     // where, on the way to the next colour, it is half-way there
                        Label { text: "Middle"; width: 64; anchors.verticalCenter: parent.verticalCenter }
                        SetSlider { width: 240; enabled: !ged.lastOne; value: ((ged.cur.mid === undefined ? 0.5 : ged.cur.mid) - 0.05) / 0.9; onMoved: function (v) { ged.change("mid", 0.05 + v * 0.9) } }
                        Label { text: Math.round((ged.cur.mid === undefined ? 0.5 : ged.cur.mid) * 100) + "%"; font.family: Theme.t.fontMono; anchors.verticalCenter: parent.verticalCenter } }
                    Label { y: 208; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Click the bar to add the front colour there. Drag a marker to move it. The ringed one is the one the buttons and sliders change; Middle is where it has half turned into the next colour." } }
                // --- the history: click a step to go back to it (or forward again)
                ListView { id: histList; objectName: "historyList"; visible: card.kind === "history"; x: 12; y: 56; width: parent.width - 24; height: parent.height - 120; clip: true
                    boundsBehavior: Flickable.StopAtBounds; model: card.kind === "history" ? Backend.history : []
                    onCountChanged: if (visible) positionViewAtEnd()
                    delegate: Pressable { required property var modelData; required property int index; width: histList.width; height: 34; radius: 10
                        color: modelData.state === "now" ? Qt.alpha(Theme.t.accent, 0.2) : (hovered ? Theme.t.hover : "transparent")
                        onClicked: Backend.historyTo(index)
                        Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; size: 13; name: index === 0 ? "image" : "history"
                            ink: modelData.state === "undone" ? Theme.t.text_tertiary : modelData.state === "now" ? Theme.t.accent : Theme.t.icon }
                        Label { x: 32; width: parent.width - 44; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 13
                            color: modelData.state === "undone" ? Theme.t.text_tertiary : Theme.t.text; font.italic: modelData.state === "undone" } } }
                Label { visible: card.kind === "history"; x: 24; anchors { bottom: parent.bottom; bottomMargin: 26 } width: parent.width - 150; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                    text: "Click a step to go back to it. The greyed ones come back with a click, until you change something." }
                // --- layer styles
                Flickable { objectName: "stylesSheet"; visible: card.kind === "styles"; x: 20; y: 56; width: parent.width - 40; height: parent.height - 120; clip: true
                    contentHeight: fxCol.height + 10; boundsBehavior: Flickable.StopAtBounds
                    Column { id: fxCol; width: parent.width; spacing: 6
                        // looks to start from, and a style from another layer
                        Flow { width: fxCol.width; spacing: 6
                            Repeater { model: card.kind === "styles" ? Backend.stylePresets : []
                                Pressable { required property var modelData; objectName: "fxPreset_" + modelData.id; height: 28; width: presetName.implicitWidth + 22; radius: 8
                                    color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                                    onClicked: Backend.applyStylePreset(modelData.id)
                                    Label { id: presetName; anchors.centerIn: parent; text: parent.modelData.name; font.pixelSize: 12 } } }
                            Pressable { objectName: "fxCopy"; height: 28; width: copyName.implicitWidth + 22; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                                border.width: 1; border.color: Theme.t.islandLine; onClicked: Backend.copyStyle()
                                Label { id: copyName; anchors.centerIn: parent; text: "Copy Style"; font.pixelSize: 12 } }
                            Pressable { objectName: "fxPaste"; visible: Backend.styleCopied; height: 28; width: pasteName.implicitWidth + 22; radius: 8
                                color: hovered ? Theme.t.hover : "transparent"; border.width: 1; border.color: Theme.t.islandLine; onClicked: Backend.pasteStyle()
                                Label { id: pasteName; anchors.centerIn: parent; text: "Paste Style"; font.pixelSize: 12 } } }
                        // Fill: the layer's own pixels, fainter, its styles as they are
                        Row { spacing: 8; width: fxCol.width; height: 34
                            Label { text: "Fill"; font.pixelSize: 13; font.weight: Font.DemiBold; width: 90; anchors.verticalCenter: parent.verticalCenter }
                            SetSlider { objectName: "fxFill"; width: parent.width - 160; anchors.verticalCenter: parent.verticalCenter
                                value: Backend.styles.fill ? Backend.styles.fill.amount : 1; onMoved: function (v) { Backend.setFx("fill", "amount", v) } }
                            Label { text: Math.round((Backend.styles.fill ? Backend.styles.fill.amount : 1) * 100) + "%"; font.pixelSize: 11; font.family: Theme.t.fontMono
                                anchors.verticalCenter: parent.verticalCenter } }
                        Repeater { model: card.kind === "styles" ? ["shadow", "glow", "stroke", "bevel", "innerglow", "inner", "gradient", "overlay"] : []
                            Column { id: fxSec; required property string modelData; width: fxCol.width; spacing: 4
                                readonly property var st: Backend.styles[modelData] || ({})
                                readonly property var knobs: ({ shadow: [["opacity", "See-through", 0, 1, 100, "%"], ["angle", "Light from", 0, 360, 1, "°"], ["distance", "Distance", 0, 100, 1, " px"], ["size", "Softness", 0, 100, 1, " px"], ["spread", "Spread", 0, 1, 100, "%"]],
                                                                glow: [["opacity", "See-through", 0, 1, 100, "%"], ["size", "Size", 0, 120, 1, " px"], ["spread", "Spread", 0, 1, 100, "%"]],
                                                                stroke: [["width", "Width", 0, 60, 1, " px"], ["opacity", "See-through", 0, 1, 100, "%"]],
                                                                bevel: [["depth", "Depth", 0, 3, 100, "%"], ["size", "Size", 0, 60, 1, " px"], ["soften", "Soften", 0, 16, 1, " px"], ["angle", "Light from", 0, 360, 1, "°"],
                                                                        ["altitude", "Light's height", 0, 90, 1, "°"], ["hopacity", "Light", 0, 1, 100, "%"], ["sopacity", "Shade", 0, 1, 100, "%"]],
                                                                innerglow: [["opacity", "See-through", 0, 1, 100, "%"], ["size", "Size", 0, 80, 1, " px"], ["choke", "Choke", 0, 1, 100, "%"]],
                                                                inner: [["opacity", "See-through", 0, 1, 100, "%"], ["angle", "Light from", 0, 360, 1, "°"], ["distance", "Distance", 0, 60, 1, " px"], ["size", "Softness", 0, 60, 1, " px"]],
                                                                gradient: [["angle", "Angle", 0, 360, 1, "°"], ["scale", "Scale", 0.1, 1.5, 100, "%"], ["opacity", "See-through", 0, 1, 100, "%"]],
                                                                overlay: [["opacity", "See-through", 0, 1, 100, "%"]] })[modelData]
                                readonly property var picks: ({ stroke: [["where", [["outside", "Outside"], ["centre", "Centre"], ["inside", "Inside"]]]],
                                                                bevel: [["kind", [["inner", "Inner"], ["outer", "Outer"], ["emboss", "Emboss"], ["pillow", "Pillow"]]], ["direction", [["up", "Up"], ["down", "Down"]]]],
                                                                innerglow: [["source", [["edge", "From the edge"], ["centre", "From the centre"]]]] })[modelData] || []
                                readonly property var paints: ({ bevel: [["highlight", "Light"], ["shadowc", "Shade"]], gradient: [] })[modelData] || [["colour", ""]]
                                readonly property var blends: ({ inner: [["blend", "Blend"]], innerglow: [["blend", "Blend"]], overlay: [["blend", "Blend"]], gradient: [["blend", "Blend"]],
                                                                 bevel: [["hblend", "Light's blend"], ["sblend", "Shade's blend"]] })[modelData] || []
                                Row { spacing: 10; height: 34
                                    Toggle { objectName: "fxToggle_" + fxSec.modelData; anchors.verticalCenter: parent.verticalCenter; on: !!fxSec.st.on; onToggled: function (v) { Backend.setFx(fxSec.modelData, "on", v) } }
                                    Label { anchors.verticalCenter: parent.verticalCenter; text: fxSec.st.name || ""; font.pixelSize: 13; font.weight: Font.DemiBold } }
                                Column { visible: !!fxSec.st.on; width: parent.width; spacing: 4; leftPadding: 8
                                    Repeater { model: fxSec.picks
                                        SetChoice { required property var modelData; objectName: "fxPick_" + fxSec.modelData + "_" + modelData[0]; each: modelData[1].length > 3 ? 78 : 100
                                            value: fxSec.st[modelData[0]] || modelData[1][0][0]; options: modelData[1]; onPicked: function (v) { Backend.setFx(fxSec.modelData, modelData[0], v) } } }
                                    Repeater { model: fxSec.paints
                                        Row { required property var modelData; spacing: 6
                                            Label { visible: modelData[1] !== ""; text: modelData[1]; font.pixelSize: 11; width: 44; anchors.verticalCenter: parent.verticalCenter }
                                            Repeater { model: [Backend.fgColour].concat(Backend.swatches.slice(0, modelData[1] !== "" ? 9 : 11))
                                                Rectangle { id: sw; required property string modelData; width: 22; height: 22; radius: 7; color: modelData
                                                    readonly property string prop: parent.modelData[0]
                                                    readonly property bool chosen: !!fxSec.st[prop] && Qt.color(fxSec.st[prop]) === Qt.color(modelData)
                                                    border.width: chosen ? 3 : 1; border.color: chosen ? Theme.t.accent : Theme.t.islandLine
                                                    MouseArea { anchors.fill: parent; onClicked: Backend.setFx(fxSec.modelData, sw.prop, sw.modelData) } } } } }
                                    Flow { visible: fxSec.modelData === "gradient"; width: fxSec.width - 8; spacing: 6
                                        Repeater { model: fxSec.modelData === "gradient" ? Backend.fxGradients : []
                                            Rectangle { id: gsw; required property var modelData; objectName: "fxGradient_" + modelData.id; width: 62; height: 24; radius: 6; color: "transparent"
                                                border.width: fxSec.st.gradient === modelData.id ? 3 : 1; border.color: fxSec.st.gradient === modelData.id ? Theme.t.accent : Theme.t.islandLine
                                                Canvas { anchors.fill: parent; anchors.margins: 3
                                                    onPaint: { var c = getContext("2d"); var g = c.createLinearGradient(0, 0, width, 0)
                                                               for (var i = 0; i < gsw.modelData.stops.length; i++) g.addColorStop(gsw.modelData.stops[i][0], gsw.modelData.stops[i][1])
                                                               c.fillStyle = g; c.fillRect(0, 0, width, height) } }
                                                MouseArea { anchors.fill: parent; onClicked: Backend.setFx("gradient", "gradient", gsw.modelData.id) } } }
                                        Row { spacing: 6; height: 24
                                            Toggle { objectName: "fxReverse"; anchors.verticalCenter: parent.verticalCenter; on: !!fxSec.st.reverse; onToggled: function (v) { Backend.setFx("gradient", "reverse", v) } }
                                            Label { text: "Reverse"; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter } } }
                                    Repeater { model: fxSec.knobs
                                        Row { required property var modelData; spacing: 8; width: fxSec.width - 8
                                            Label { text: modelData[1]; font.pixelSize: 11; width: 82; anchors.verticalCenter: parent.verticalCenter }
                                            SetSlider { width: parent.width - 150; anchors.verticalCenter: parent.verticalCenter
                                                value: ((fxSec.st[modelData[0]] || 0) - modelData[2]) / (modelData[3] - modelData[2])
                                                onMoved: function (v) { Backend.setFx(fxSec.modelData, modelData[0], modelData[2] + v * (modelData[3] - modelData[2])) } }
                                            Label { text: Math.round((fxSec.st[modelData[0]] || 0) * modelData[4]) + modelData[5]; font.pixelSize: 11; font.family: Theme.t.fontMono
                                                anchors.verticalCenter: parent.verticalCenter } } }
                                    Repeater { model: fxSec.blends
                                        Flow { id: blendRow; required property var modelData; width: fxSec.width - 8; spacing: 4
                                            Label { text: blendRow.modelData[1]; font.pixelSize: 11; width: 82; height: 24; verticalAlignment: Text.AlignVCenter }
                                            Repeater { model: Backend.fxBlends
                                                Pressable { required property var modelData; objectName: "fxBlend_" + fxSec.modelData + "_" + blendRow.modelData[0] + "_" + modelData[0]
                                                    readonly property bool chosen: fxSec.st[blendRow.modelData[0]] === modelData[0]
                                                    height: 24; width: blendName.implicitWidth + 14; radius: 6; color: chosen ? Theme.t.accent : (hovered ? Theme.t.hover : "transparent")
                                                    border.width: 1; border.color: chosen ? Theme.t.accent : Theme.t.islandLine
                                                    onClicked: Backend.setFx(fxSec.modelData, blendRow.modelData[0], modelData[0])
                                                    Label { id: blendName; anchors.centerIn: parent; text: parent.modelData[1]; font.pixelSize: 11
                                                        color: parent.chosen ? Theme.t.onAccent : Theme.t.text } } } } } } } } } }
                // --- a colour
                Item { visible: card.kind === "colour"; x: 24; y: 58; width: parent.width - 48; height: 280
                    id: picker
                    property real hue: 0.6
                    property real sat: 0.8
                    property real val: 0.9
                    readonly property string current: card.kind !== "colour" ? "" : win.colourFor === "fg" ? Backend.fgColour : win.colourFor === "bg" ? Backend.bgColour
                                                      : win.colourFor === "fill2" ? win.fill2
                                                      : (win.p.count ? (win.colourFor === "fill" ? win.p.fill : win.p.stroke) : (win.colourFor === "fill" ? Backend.shapeStyle.fill : Backend.shapeStyle.stroke))
                    onCurrentChanged: if (current) { var c = Qt.color(current); hue = Math.max(0, c.hsvHue); sat = c.hsvSaturation; val = c.hsvValue; hex.text = current }
                    function send() { var c = Qt.hsva(hue, sat, val, 1); var s = c.toString(); hex.text = s
                        if (win.colourFor === "fg" || win.colourFor === "bg") Backend.setColour(win.colourFor, s); else Backend.setStyle(win.colourFor, s) }
                    Rectangle { id: sv; width: parent.width - 40; height: 200; radius: 8; color: Qt.hsva(picker.hue, 1, 1, 1)
                        Rectangle { anchors.fill: parent; radius: 8; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "#FFFFFFFF" } GradientStop { position: 1; color: "#00FFFFFF" } } }
                        Rectangle { anchors.fill: parent; radius: 8; gradient: Gradient { GradientStop { position: 0; color: "#00000000" } GradientStop { position: 1; color: "#FF000000" } } }
                        Rectangle { x: picker.sat * parent.width - 8; y: (1 - picker.val) * parent.height - 8; width: 16; height: 16; radius: 8; color: "transparent"; border.width: 2; border.color: "#FFFFFF" }
                        MouseArea { anchors.fill: parent
                            function at(m) { picker.sat = Math.max(0, Math.min(1, m.x / width)); picker.val = 1 - Math.max(0, Math.min(1, m.y / height)); picker.send() }
                            onPressed: function (m) { at(m) } onPositionChanged: function (m) { at(m) } } }
                    Rectangle { x: sv.width + 14; width: 26; height: 200; radius: 8
                        gradient: Gradient { GradientStop { position: 0; color: "#FF0000" } GradientStop { position: 0.17; color: "#FFFF00" } GradientStop { position: 0.33; color: "#00FF00" }
                                             GradientStop { position: 0.5; color: "#00FFFF" } GradientStop { position: 0.67; color: "#0000FF" } GradientStop { position: 0.83; color: "#FF00FF" } GradientStop { position: 1; color: "#FF0000" } }
                        Rectangle { y: picker.hue * parent.height - 3; width: parent.width; height: 6; radius: 3; color: "transparent"; border.width: 2; border.color: "#FFFFFF" }
                        MouseArea { anchors.fill: parent; function at(m) { picker.hue = Math.max(0, Math.min(0.999, m.y / height)); picker.send() }
                            onPressed: function (m) { at(m) } onPositionChanged: function (m) { at(m) } } }
                    Row { y: 216; spacing: 10
                        Rectangle { width: 36; height: 30; radius: 8; color: picker.current || "transparent"; border.width: 1; border.color: Theme.t.islandLine }
                        TextBox { id: hex; width: 120; mono: true; onAccepted: { if (win.colourFor === "fg" || win.colourFor === "bg") Backend.setColour(win.colourFor, text); else Backend.setStyle(win.colourFor, text) } }
                        Btn { visible: win.colourFor === "fill" || win.colourFor === "stroke"; text: "None"; onClicked: Backend.setStyle(win.colourFor, "") } } }
                // --- a size, an amount, a name
                Column { visible: ["custom", "canvas", "imagesize", "filter", "feather", "grow", "strokesel", "smoothsel", "refinesel", "bordersel", "rename", "range", "keepaction"].indexOf(card.kind) >= 0; x: 24; y: 58; width: parent.width - 48; spacing: 12
                    Row { visible: ["custom", "canvas", "imagesize"].indexOf(card.kind) >= 0; spacing: 10
                        Column { spacing: 4; Label { text: "Width (px)"; secondary: true; font.pixelSize: 11 } TextBox { id: wBox; width: 120; text: win.sheetData.w || ""
                            onEdited: if (card.kind === "imagesize" && win.sheetData.keep && Number(text) > 0) hBox.text = String(Math.round(Number(text) * Backend.docH / Backend.docW)) } }
                        Column { spacing: 4; Label { text: "Height (px)"; secondary: true; font.pixelSize: 11 } TextBox { id: hBox; width: 120; text: win.sheetData.h || "" } }
                        Column { visible: card.kind === "imagesize"; spacing: 4; Label { text: "Keep the shape"; secondary: true; font.pixelSize: 11 }
                            Toggle { on: !!win.sheetData.keep; onToggled: function (v) { var d = win.sheetData; d.keep = v; win.sheetData = d } } } }
                    Grid { visible: card.kind === "canvas"; columns: 3; spacing: 4
                        Repeater { model: ["tl", "t", "tr", "l", "c", "r", "bl", "b", "br"]
                            Rectangle { required property string modelData; width: 26; height: 26; radius: 6; color: win.sheetData.anchor === modelData ? Theme.t.accent : Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                                MouseArea { anchors.fill: parent; onClicked: { var d = win.sheetData; d.anchor = modelData; win.sheetData = d } } } } }
                    Label { visible: card.kind === "canvas"; text: "Where the picture sits on the new canvas"; secondary: true; font.pixelSize: 11 }
                    Flow { visible: card.kind === "range"; width: parent.width; spacing: 6        // what to choose: the front colour, a band of tones, a family of hues
                        Repeater { model: card.kind === "range" ? Backend.ranges : []
                            Pressable { required property var modelData; width: rgL.width + 22; height: 28; radius: 9
                                color: (win.sheetData.what || "colour") === modelData.id ? Qt.alpha(Theme.t.accent, 0.28) : (hovered ? Theme.t.hover : Qt.alpha(Theme.t.text, 0.06))
                                onClicked: { win.sheetData = { what: modelData.id, v: win.sheetData.v !== undefined ? win.sheetData.v : 0.4 }; tryRange.restart() }
                                Label { id: rgL; anchors.centerIn: parent; text: modelData.name; font.pixelSize: 12 } } } }
                    Row { visible: ["filter", "feather", "grow", "strokesel", "smoothsel", "refinesel", "bordersel", "range"].indexOf(card.kind) >= 0; spacing: 10
                        Label { text: card.kind === "range" ? "Range" : card.kind === "refinesel" ? "Reach" : card.kind === "smoothsel" ? "Roundness" : card.kind === "bordersel" ? "Width" : card.kind === "feather" ? "Softness" : card.kind === "grow" ? "Shrink · Grow" : card.kind === "strokesel" ? "Width" : "Amount"; anchors.verticalCenter: parent.verticalCenter }
                        SetSlider { id: amount; width: 240; value: win.sheetData.v !== undefined ? win.sheetData.v : 0.4; onMoved: function (v) { var d = win.sheetData; d.v = v; win.sheetData = d; if (card.kind === "filter") tryFilter.restart(); if (card.kind === "range") tryRange.restart() } }
                        Timer { id: tryRange; interval: 120; onTriggered: if (win.sheet === "range") Backend.previewRange(win.sheetData.what || "colour", win.sheetData.v !== undefined ? win.sheetData.v : 0.4) }
                        Timer { id: tryFilter; interval: 140; onTriggered: if (win.sheet === "filter") Backend.previewFilter(win.sheetData.id, win.sheetData.v !== undefined ? win.sheetData.v : 0.4) }
                        Label { text: card.kind === "refinesel" ? Math.max(2, Math.round(amount.live * 60)) + " px" : card.kind === "smoothsel" ? Math.max(1, Math.round(amount.live * 40)) + " px" : card.kind === "bordersel" ? Math.max(2, Math.round(amount.live * 80)) + " px" : card.kind === "strokesel" ? Math.max(1, Math.round(amount.live * 40)) + " px" : card.kind === "feather" ? Math.round(amount.live * 50) + " px" : card.kind === "grow" ? Math.round((amount.live - 0.5) * 60) + " px" : Math.round(amount.live * 100) + "%"; font.family: Theme.t.fontMono; anchors.verticalCenter: parent.verticalCenter } }
                    SetChoice { visible: card.kind === "strokesel"; each: 84; value: win.sheetData.where || "centre"
                        options: [["inside", "Inside"], ["centre", "On the edge"], ["outside", "Outside"]]; onPicked: function (v) { var d = win.sheetData; d.where = v; win.sheetData = d } }
                    Label { visible: card.kind === "range"; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "What would be selected is washed in colour. For the front colour, pick it from the picture first with the eyedropper." }
                    TextBox { visible: card.kind === "rename" || card.kind === "keepaction"; id: nameBox; width: parent.width; text: win.sheetData.name || ""; placeholder: card.kind === "keepaction" ? "Its name, like Web-ready" : ""; onAccepted: okBtn.clicked() }
                    Label { visible: card.kind === "keepaction"; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Automate › Actions plays it on the open picture, or on every picture in a folder." } }
                // --- the actions kept
                ListView { id: actList; visible: card.kind === "actions"; x: 12; y: 56; width: parent.width - 24; height: parent.height - 120; clip: true; spacing: 4
                    boundsBehavior: Flickable.StopAtBounds; model: card.kind === "actions" ? Backend.actions : []
                    delegate: Rectangle { required property var modelData; width: actList.width; height: 64; radius: 12; color: Theme.t.group
                        Column { x: 12; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 250; spacing: 2
                            Label { text: modelData.name; font.weight: Font.DemiBold; elide: Text.ElideRight; width: parent.width }
                            Label { text: modelData.count + (modelData.count === 1 ? " step: " : " steps: ") + modelData.steps.join(", "); secondary: true; font.pixelSize: 11; elide: Text.ElideRight; width: parent.width } }
                        Row { anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } spacing: 4
                            Btn { text: "Play"; enabled: Backend.hasDoc; onClicked: { var i = modelData.index; win.sheet = ""; Backend.playAction(i) } }
                            Btn { text: "On a Folder…"; onClicked: { var m = modelData; win.startBrowse(""); win.open("batch", { action: m.index, name: m.name }) } }
                            Seg { icon: "trash"; tip: "Delete"; onClicked: Backend.deleteAction(modelData.index) } } }
                    Label { visible: Backend.actions.length === 0; width: parent.width; wrapMode: Text.WordWrap; secondary: true
                        text: "No actions yet. Automate › Start Recording, do what you'd do to every picture (a size, a filter, an adjustment…), then Stop Recording to keep it." } }
                // --- the file browser for open, save and export
                Item { visible: card.browsing; x: 16; y: 54; width: parent.width - 32; height: parent.height - 54 - (card.kind === "open" ? 64 : card.kind === "export" ? 168 : 140)
                    Row { id: crumbs; x: 8; spacing: 6; height: 30
                        Seg { icon: "up"; tip: "Up a folder"; onClicked: { var p = win.browseAt.replace(/\/[^\/]+\/?$/, ""); win.browseAt = p || "/" } }
                        Seg { icon: "home"; tip: "Home"; onClicked: win.browseAt = Backend.home }
                        Seg { icon: "image"; tip: "Pictures"; onClicked: win.browseAt = Backend.home + "/Pictures" }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: win.browseAt.replace(Backend.home, "~"); width: card.width - 180; elide: Text.ElideLeft; font.pixelSize: 12 } }
                    ListView { id: files; y: 36; width: parent.width; height: parent.height - 36; clip: true; boundsBehavior: Flickable.StopAtBounds
                        model: card.browsing && win.browseAt ? Backend.browse(win.browseAt) : []
                        delegate: Pressable { required property var modelData; width: files.width; height: 36; radius: 9; color: hovered ? Theme.t.hover : "transparent"
                            onClicked: { var m = modelData                      // read first: closing the sheet ends this row
                                if (m.dir) win.browseAt = m.path
                                else if (card.kind === "open") { var place = win.sheetData.place, path = m.path; win.sheet = ""; if (place) Backend.placeFile(path); else win.replaceDoc(function () { Backend.open(path) }) }
                                else if (card.kind === "merge") { var d = win.sheetData; var at = (d.picked || []).indexOf(m.path); d.picked = at >= 0 ? d.picked.filter(function (x) { return x !== m.path }) : (d.picked || []).concat([m.path]); win.sheetData = d }
                                else if (card.kind !== "batch") saveName.text = m.name.replace(/\.(png|jpe?g|webp|tiff?|bmp|psd|ora|svg|pdf|gif|easel)$/i, "") }
                            Glyph { visible: card.kind === "merge" && (win.sheetData.picked || []).indexOf(modelData.path) >= 0; anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } name: "check"; size: 15; ink: Theme.t.accent }
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: modelData.dir ? "folder" : "image"; size: 15; ink: modelData.dir ? Theme.t.icon : Theme.t.accent }
                            Label { x: 36; width: parent.width - 50; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; text: modelData.name; font.pixelSize: 12 } } } }
                Column { visible: card.kind === "save" || card.kind === "export"; x: 24; anchors { bottom: parent.bottom; bottomMargin: 70 } width: parent.width - 48; spacing: 8
                    Row { spacing: 10
                        TextBox { id: saveName; width: 240; text: win.sheetData.name || ""; placeholder: "Name"; onAccepted: okBtn.clicked()
                            onEdited: if (win.sheetData.replacing) win.sheetData = Object.assign({}, win.sheetData, { replacing: "" }) }   // (a new name: asked again)
                        Label { visible: !!win.sheetData.replacing; width: 300; wrapMode: Text.WordWrap; font.pixelSize: 12; color: Theme.t.danger
                            text: "There's already a file called " + (win.sheetData.replacing || "").split("/").pop() + " here. Replace it?" }
                        SetChoice { visible: card.kind === "export"; each: 46; value: win.sheetData.format || "png"
                            options: [["png", "PNG"], ["jpg", "JPEG"], ["webp", "WebP"], ["svg", "SVG"], ["pdf", "PDF"], ["psd", "PSD"], ["ora", "ORA"]]
                            onPicked: function (v) { var d = win.sheetData; d.format = v; win.sheetData = d } } }
                    Label { visible: card.kind === "export"; secondary: true; font.pixelSize: 11; width: parent.width; wrapMode: Text.WordWrap
                        text: ({ png: "Every pixel exactly, see-through parts kept.", jpg: "Small files for photos; no see-through parts.", webp: "Small files, see-through parts kept.",
                                 svg: "Shapes and type stay sharp at any size; pixel layers go in as pictures.", pdf: "For printing: shapes and type stay sharp.",
                                 psd: "Layers, blend modes and opacity, for Photoshop and anything that reads its files; shapes and type go in as pictures.",
                                 ora: "Layers, blend modes and opacity, for Krita, GIMP and MyPaint." })[win.sheetData.format || "png"] }
                    Label { visible: card.kind === "save"; secondary: true; font.pixelSize: 11; text: "An .easel file keeps every layer, group, style, smart object, mask and shape, ready to change later." } }
                Column { visible: card.kind === "merge" || card.kind === "batch"; x: 24; anchors { bottom: parent.bottom; bottomMargin: 70 } width: parent.width - 48; spacing: 8
                    SetChoice { visible: card.kind === "merge"; each: 132; value: win.sheetData.how || "panorama"
                        options: Backend.merges.map(function (m) { return [m.id, m.name] }); onPicked: function (v) { var d = win.sheetData; d.how = v; win.sheetData = d } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: card.kind === "batch" ? "Every picture in this folder, one after another; the results go in “Edited by Easel” beside them, in their own format. The pictures themselves aren't changed."
                            : ({ panorama: "Overlapping shots joined into one wide picture. About a third in common between neighbours works best.",
                                 exposures: "The same scene shot darker and lighter (on a tripod or held steady), blended so the shadows and the sky both keep their detail.",
                                 focus: "The same scene focused near, middle and far; each part comes from the photo where it's sharpest." })[win.sheetData.how || "panorama"]
                              + "  " + (win.sheetData.picked || []).length + " chosen." } }
                Row { anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 18 } spacing: 8
                    Btn { text: card.kind === "history" ? "Done" : "Cancel"; visible: card.kind !== "new" || Backend.hasDoc; onClicked: win.sheet = "" }
                    Btn { visible: card.kind === "discard"; text: "Save First"; onClicked: { var act = win.sheetData.act; win.sheet = ""; win.save(act) } }
                    Btn { id: okBtn; primary: true; visible: ["custom", "canvas", "imagesize", "filter", "feather", "grow", "strokesel", "smoothsel", "refinesel", "bordersel", "rename", "save", "export", "range", "gradedit", "keepaction", "merge", "batch", "discard"].indexOf(card.kind) >= 0
                        danger: card.kind === "discard" || !!win.sheetData.replacing
                        enabled: card.kind !== "merge" || (win.sheetData.picked || []).length >= 2
                        text: ({ discard: "Don't Save", keepaction: "Keep", merge: "Merge", batch: "Run on This Folder", custom: "Make", canvas: "Change", imagesize: "Resize", filter: "Apply", feather: "Feather", grow: "Change", strokesel: "Draw", smoothsel: "Smooth", refinesel: "Refine", bordersel: "Select", range: "Select", gradedit: "Keep", rename: "Rename", save: win.sheetData.replacing ? "Replace" : "Save", export: win.sheetData.replacing ? "Replace" : "Export" })[card.kind] || "OK"
                        onClicked: win.finishSheet() }
                    Btn { visible: card.kind === "styles"; text: "Clear All"; onClicked: Backend.clearFx() }
                    Btn { visible: card.kind === "colour" || card.kind === "styles"; text: "Done"; primary: true; onClicked: win.sheet = "" } }
                // the "new" sheet over an open picture: the same presets
                Flow { visible: card.kind === "new"; x: 20; y: 58; width: parent.width - 40; spacing: 8
                    Repeater { model: card.kind === "new" ? Backend.presets : []
                        Pressable { required property var modelData; width: 140; height: 46; radius: 10; color: hovered ? Theme.t.hover : Theme.t.group
                            onClicked: { var m = modelData; var be = Backend; win.sheet = ""; win.replaceDoc(function () { be.newDoc(m.w, m.h, "#FFFFFF") }) }
                            Column { x: 10; anchors.verticalCenter: parent.verticalCenter
                                Label { text: modelData.name; font.pixelSize: 12; font.weight: Font.DemiBold }
                                Label { text: modelData.w + " × " + modelData.h; font.pixelSize: 10; secondary: true } } } }
                    Pressable { width: 140; height: 46; radius: 10; color: hovered ? Theme.t.hover : Theme.t.group; onClicked: win.open("custom", { w: "1600", h: "1200" })
                        Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "Your own size…"; font.pixelSize: 12; font.weight: Font.DemiBold } } }
            } },
        // ---------------------------------------------------------------- a folder being worked through: the window waits
        Rectangle { visible: Backend.batchState.on; anchors.fill: parent; z: 60; radius: win.r; color: "#99000000"
            MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; hoverEnabled: true }
            Rectangle { anchors.centerIn: parent; width: 380; height: 70; radius: 18; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                Label { anchors { left: parent.left; leftMargin: 20; verticalCenter: parent.verticalCenter } text: "Working through the folder… " + Backend.batchState.done + " of " + Backend.batchState.of; font.weight: Font.DemiBold }
                Btn { anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } text: "Stop"; onClicked: Backend.cancelBatch() } } }
    ]


    Rectangle { visible: Backend.recording; z: 30; anchors { top: parent.top; topMargin: 14; horizontalCenter: parent.horizontalCenter } width: recRow.width + 22; height: 28; radius: 14; color: Qt.alpha(Theme.t.danger, 0.18); border.width: 1; border.color: Theme.t.danger
        Row { id: recRow; anchors.centerIn: parent; spacing: 7
            Rectangle { width: 9; height: 9; radius: 4.5; color: Theme.t.danger; anchors.verticalCenter: parent.verticalCenter }
            Label { text: "Recording an action"; font.pixelSize: 12; font.weight: Font.DemiBold } } }

    // ---------------------------------------------------------------- the menu
    Rectangle { visible: win.menuOpen; z: 36; x: 120; y: 58; width: menuRow.width + 24; height: menuRow.height + 24; radius: 16; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        MouseArea { anchors.fill: parent }
        Flow { id: menuRow; x: 12; y: 12; spacing: 18; width: Math.min(6 * win.menuCol + 5 * 18, Math.max(win.menuCol, win.menuRoom))
            Repeater {
                model: [
                    { title: "Image", items: [["Canvas Size…", "canvas"], ["Image Size…", "imagesize"], ["Crop to Selection", "cropsel"], ["Trim Edges", "trim"], ["Rotate Right", "cw"], ["Rotate Left", "ccw"], ["Rotate 180°", "180"], ["Flip Across", "fliph"], ["Flip Upside Down", "flipv"], ["Colour Profile…", "profile"]] },
                    { title: "Select", items: [["Select Subject", "selsubject"], ["Select All", "all"], ["Deselect", "none"], ["Invert", "invert"], ["Quick Mask", "quickmask"], ["Feather…", "feather"], ["Grow or Shrink…", "grow"], ["Smooth…", "smoothsel"], ["Colour Range…", "range"], ["Refine Edge…", "refinesel"], ["Border…", "bordersel"], ["Make a Brush from It", "makebrush"], ["Copy to New Layer", "copylayer"], ["Cut to New Layer", "cutlayer"], ["Fill with Colour", "fill"], ["Fill with Surroundings", "aware"], ["Outline…", "strokesel"], ["Delete Inside", "clear"]] },
                    { title: "Layer", items: [["New Pixel Layer", "newpixel"], ["New Vector Layer", "newvector"], ["New Adjustment…", "adjust"], ["Place a Picture…", "place"], ["Layer Style…", "styles"],
                                              ["New Folder", "newfolder"], ["Put in a Folder", "group"], ["Take Out of the Folder", "ungroup"], [Backend.activeLayer.clip ? "Release from the Layer Below" : "Clip to the Layer Below", "clip"],
                                              [Backend.activeLayer.lockAlpha ? "Unlock Transparency" : "Lock Transparency", "lockalpha"], ["Convert to Smart Object", "smart"], ["Duplicate", "duplicate"], ["Merge Down", "merge"], ["Flatten", "flatten"], ["Rasterise", "rasterise"], ["Delete Layer", "delete"]] },
                    { title: "View", items: [[(Backend.rulersOn ? "Hide" : "Show") + " Rulers", "rulers"], [(Backend.snapOn ? "Stop Snapping" : "Snap to Guides"), "snap"], ["Clear Guides", "noguides"],
                                             ["Fit on Screen", "fit"], ["Actual Size", "actual"],
                                             [Backend.colour.proofing ? "Stop Proofing" : "Proof Colours", "proof"], ["Proof Setup…", "proofsetup"],
                                             [(Backend.colour.gamut ? "Hide" : "Show") + " Gamut Warning", "gamut"]] },
                    { title: "Filters", items: Backend.filters.map(function (f) { return [f.name + ([ "invert", "desaturate", "autolevels"].indexOf(f.id) < 0 ? "…" : ""), "f:" + f.id] }) },
                    { title: "Automate", items: [[Backend.recording ? "Stop Recording…" : "Start Recording", "record"], ["Actions…", "actions"], ["Merge Photos…", "merge"]] } ]
                Column { required property var modelData; spacing: 1; width: win.menuCol
                    Label { text: modelData.title.toUpperCase(); secondary: true; font.pixelSize: 10; font.weight: Font.DemiBold; bottomPadding: 4; leftPadding: 8 }
                    Repeater { model: modelData.items
                        Pressable { required property var modelData; width: win.menuCol; height: 28; radius: 8; color: hovered ? Theme.t.hover : "transparent"; enabled: Backend.hasDoc || modelData[1] === "merge" || modelData[1] === "actions"; opacity: enabled ? 1 : 0.4
                            onClicked: win.act(modelData[1])
                            Label { x: 8; width: parent.width - 16 - menuKey.width; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; font.pixelSize: 12 }
                            Label { id: menuKey; anchors { right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter } text: win.keysFor[modelData[1]] || ""; font.pixelSize: 10; secondary: true } } } } } } }
    MouseArea { visible: win.menuOpen; anchors.fill: parent; z: 35; onClicked: win.menuOpen = false }
    // the keys that do what a menu item does, shown beside it
    readonly property var keysFor: ({ all: "Ctrl+A", none: "Ctrl+D", invert: "Ctrl+Shift+I", quickmask: "Q", newpixel: "Ctrl+Shift+N", group: "Ctrl+G", ungroup: "Ctrl+Shift+G",
                                      clip: "Ctrl+Alt+G", duplicate: "Ctrl+J", delete: "Del", rulers: "Ctrl+R", snap: "Ctrl+;", fit: "Ctrl+0", actual: "Ctrl+1", paste: "Ctrl+V",
                                      pickcolour: "Alt+click", rename: "Double-click", transform: "Ctrl+T", clear: "Del",
                                      proof: "Ctrl+Y", gamut: "Ctrl+Shift+Y" })

    // ---------------------------------------------------------------- right-click menus: a layer, the layers, the picture
    property string ctxKind: ""
    property real ctxX: 0
    property real ctxY: 0
    property bool ctxColour: false
    function menuAt(x, y, kind, colour) { ctxX = x; ctxY = y; ctxKind = kind; ctxColour = !!colour; menuOpen = false }
    readonly property var ctxItems: {
        var l = Backend.activeLayer || ({}), out = []
        var adds = [["New Pixel Layer", "newpixel"], ["New Vector Layer", "newvector"], ["New Adjustment Layer…", "adjust"], ["New Folder", "newfolder"]]
        if (ctxKind === "layer") {
            out = [["Rename…", "rename"], ["Layer Settings…", "layer"], ["Layer Style…", "styles"], ["Duplicate", "duplicate"], ["Delete", "delete"], ["-", ""],
                   ["Put in a Folder", "group"]]
            if (l.kind === "group") out.push(["Take Out of the Folder", "ungroup"])
            out = out.concat([["Merge Down", "mergedown"], [l.visible === false ? "Show" : "Hide", "visible"], [l.locked ? "Unlock" : "Lock", "lock"], ["-", ""]]).concat(adds)
        } else if (ctxKind === "layers") out = adds
        else if (ctxKind === "canvas") {
            if (ctxColour) out.push(["Pick This Colour", "pickcolour"], ["-", ""])
            out = out.concat(adds).concat([["-", ""], ["Paste", "paste"], ["Select All", "all"], ["Deselect", "none"], ["Transform…", "transform"], ["-", ""], ["Duplicate Layer", "duplicate"], ["Delete Layer", "deletelayer"]])
        }
        return out
    }
    function ctxDo(what) {
        var l = Backend.activeLayer || ({}), kind = ctxKind
        ctxKind = ""
        if (what === "rename") open("rename", { id: l.id, name: l.name })
        else if (what === "layer") open("layer")
        else if (what === "visible") Backend.setLayer(l.id, "visible", l.visible === false)
        else if (what === "lock") Backend.setLayer(l.id, "locked", !l.locked)
        else if (what === "mergedown") Backend.mergeDown()
        else if (what === "deletelayer") Backend.deleteLayer()
        else if (what === "newfolder") Backend.newFolder()
        else if (what === "pickcolour") view.pickColourAtMenu()
        else if (what === "paste") Backend.paste()
        else if (what === "transform") Backend.startTransform()
        else act(what)
        if (kind === "canvas") view.forceActiveFocus()
    }
    MouseArea { visible: win.ctxKind !== ""; anchors.fill: parent; z: 37; acceptedButtons: Qt.AllButtons; onPressed: win.ctxKind = "" }
    Rectangle { id: ctxMenu; objectName: "ctxMenu"; visible: win.ctxKind !== ""; z: 38; width: 236; height: ctxCol.height + 12; radius: 14
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        x: Math.max(8, Math.min(win.width - width - 8, win.ctxX)); y: Math.max(8, Math.min(win.height - height - 8, win.ctxY))
        Column { id: ctxCol; x: 6; y: 6; width: parent.width - 12
            Repeater { model: win.ctxItems
                Item { required property var modelData; width: ctxCol.width; height: modelData[0] === "-" ? 9 : 30
                    Rectangle { visible: parent.modelData[0] === "-"; anchors.centerIn: parent; width: parent.width - 12; height: 1; color: Theme.t.islandLine }
                    Pressable { visible: parent.modelData[0] !== "-"; anchors.fill: parent; radius: 8; color: hovered ? Theme.t.hover : "transparent"
                        objectName: "ctx-" + parent.modelData[1]
                        onClicked: win.ctxDo(parent.modelData[1])
                        Label { x: 10; anchors.verticalCenter: parent.verticalCenter; text: parent.parent.modelData[0]; font.pixelSize: 12
                            color: ["delete", "deletelayer"].indexOf(parent.parent.modelData[1]) >= 0 ? Theme.t.danger : Theme.t.text }
                        Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } font.pixelSize: 10; secondary: true
                            text: win.keysFor[parent.parent.modelData[1]] || (parent.parent.modelData[1] === "deletelayer" ? "" : "") } } } } } }
    // Delete takes away the layer when a layer was the last thing picked (else what's in the selection, on the picture)
    Shortcut { sequences: ["Delete", "Backspace"]; enabled: Backend.hasDoc && Backend.layerPicked && !win.textOpen && win.sheet === "" && win.ctxKind === ""
        onActivated: Backend.deleteKey() }
    function act(what) {
        menuOpen = false
        if (what.indexOf("f:") === 0) { var id = what.slice(2); if (["invert", "desaturate", "autolevels"].indexOf(id) >= 0) Backend.applyFilter(id, 1); else { open("filter", { id: id, v: 0.4 }); Backend.previewFilter(id, 0.4) }; return }
        var direct = { cropsel: Backend.applyCrop, trim: Backend.trim, all: Backend.selectAll, none: Backend.deselect, invert: Backend.invertSelection, fill: Backend.fillSelection, aware: Backend.fillAware,
                       clear: Backend.clearSelection, duplicate: Backend.duplicateLayer, merge: Backend.mergeDown, flatten: Backend.flatten, rasterise: Backend.rasterize, delete: Backend.deleteLayer,
                       group: Backend.groupLayer, ungroup: Backend.ungroup, newfolder: Backend.newFolder, clip: Backend.clipLayer, lockalpha: Backend.lockTransparency, quickmask: Backend.quickMask, selsubject: Backend.selectSubject, makebrush: Backend.brushFromSelection, smart: Backend.convertToSmart, noguides: Backend.clearGuides, fit: view.fit, actual: view.actualSize,
                       rulers: function () { Backend.setRulers(!Backend.rulersOn) }, snap: function () { Backend.setSnap(!Backend.snapOn) } }
        if (direct[what]) { direct[what](); return }
        if (["cw", "ccw", "180", "fliph", "flipv"].indexOf(what) >= 0) { Backend.transformCanvas(what); view.fit(); return }
        if (what === "copylayer" || what === "cutlayer") { Backend.layerFromSelection(what === "cutlayer"); return }
        if (what === "newpixel" || what === "newvector") { Backend.addLayer(what === "newpixel" ? "pixel" : "vector"); return }
        if (what === "proof") { Backend.setProof("on", !Backend.colour.proofing); if (Backend.colour.proofing) win.proofOpen = true; return }
        if (what === "proofsetup") { if (!Backend.colour.proofing) Backend.setProof("on", true); win.proofOpen = true; return }
        if (what === "gamut") { if (!Backend.colour.proofing) Backend.setProof("on", true); Backend.setProof("gamut", !Backend.colour.gamut); return }
        if (what === "profile") { open("profile", { how: "convert" }); return }
        if (what === "canvas") open("canvas", { w: String(Backend.docW), h: String(Backend.docH), anchor: "c" })
        else if (what === "imagesize") open("imagesize", { w: String(Backend.docW), h: String(Backend.docH), keep: true })
        else if (what === "feather") open("feather", { v: 0.2 })
        else if (what === "grow") open("grow", { v: 0.5 })
        else if (what === "strokesel") open("strokesel", { v: 0.1, where: "centre" })
        else if (what === "smoothsel") open("smoothsel", { v: 0.15 })
        else if (what === "refinesel") open("refinesel", { v: 0.2 })
        else if (what === "range") { open("range", { v: 0.4, what: "colour" }); Backend.previewRange("colour", 0.4) }
        else if (what === "bordersel") open("bordersel", { v: 0.2 })
        else if (what === "adjust") open("adjust")
        else if (what === "styles") open("styles")
        else if (what === "place") { startBrowse(""); open("open", { place: true }) }
        else if (what === "record") { if (Backend.recording) open("keepaction", { name: "" }); else Backend.startRecording() }
        else if (what === "actions") open("actions")
        else if (what === "merge") { startBrowse(""); open("merge", { how: "panorama", picked: [] }) }
    }


    function pickFromList(kind, id) {
        sheet = ""
        if (kind === "gradients") Backend.setOption("gradient", id)
        else if (kind === "brushes") Backend.setBrushPreset(id)
        else if (kind === "blend") Backend.setLayer(Backend.activeLayer.id, "blend", id)
        else if (kind === "fonts") Backend.setTextStyle("font", id)
        else if (kind === "adjust") Backend.addAdjustment(id)
        else if (kind === "combine") Backend.combine(id)
        else if (kind === "arrange") { if (id === "del") Backend.deleteShapes(); else if (id === "outline") { Backend.outline(); Backend.setTool("nodes") } else if (id === "onpath") Backend.textOnPath(); else if (id === "offpath") Backend.textOffPath(); else if (id.indexOf("a:") === 0) Backend.align(id.slice(2)); else Backend.arrange(id) }
        else if (kind === "layer") {
            if (id.indexOf("mask:") === 0) Backend.addMask(id.slice(5))
            else if (id === "styles") open("styles")
            else ({ clip: Backend.clipLayer, lockalpha: Backend.lockTransparency, editmask: function () { Backend.editMask(true) }, applymask: Backend.applyMask, deletemask: Backend.deleteMask, duplicate: Backend.duplicateLayer,
                    merge: Backend.mergeDown, rasterise: Backend.rasterize, delete: Backend.deleteLayer, group: Backend.groupLayer, ungroup: Backend.ungroup,
                    smart: Backend.convertToSmart })[id]()
        }
    }
    function finishSheet() {
        var k = sheet, d = sheetData
        if (k === "custom") { var nw = Number(wBox.text) || 1600, nh = Number(hBox.text) || 1200, nb = Backend.hasDoc ? "#FFFFFF" : startBg.value
            sheet = ""; replaceDoc(function () { Backend.newDoc(nw, nh, nb) }) }
        else if (k === "discard") { sheet = ""; if (d.act) d.act() }
        else if (k === "canvas") { sheet = ""; Backend.canvasSize(Number(wBox.text), Number(hBox.text), d.anchor || "c"); view.fit() }
        else if (k === "imagesize") { sheet = ""; Backend.imageSize(Number(wBox.text), Number(hBox.text)); view.fit() }
        else if (k === "filter") { sheet = ""; Backend.applyFilter(d.id, d.v !== undefined ? d.v : 0.4) }
        else if (k === "feather") { sheet = ""; Backend.feather((d.v !== undefined ? d.v : 0.2) * 50) }
        else if (k === "range") { sheet = ""; Backend.selectRange(d.what || "colour", d.v !== undefined ? d.v : 0.4) }
        else if (k === "gradedit") { sheet = ""; Backend.saveGradient(d.stops, d.key || "") }
        else if (k === "refinesel") { sheet = ""; Backend.refineSelection(Math.max(2, Math.round((d.v !== undefined ? d.v : 0.2) * 60))) }
        else if (k === "smoothsel") { sheet = ""; Backend.smoothSelection(Math.max(1, Math.round((d.v !== undefined ? d.v : 0.15) * 40))) }
        else if (k === "bordersel") { sheet = ""; Backend.borderSelection(Math.max(2, Math.round((d.v !== undefined ? d.v : 0.2) * 80))) }
        else if (k === "strokesel") { sheet = ""; Backend.strokeSelection(Math.max(1, Math.round((d.v !== undefined ? d.v : 0.1) * 40)), d.where || "centre") }
        else if (k === "grow") { sheet = ""; Backend.growSelection(Math.round(((d.v !== undefined ? d.v : 0.5) - 0.5) * 60)) }
        else if (k === "rename") { sheet = ""; Backend.setLayer(d.id, "name", nameBox.text) }
        else if (k === "keepaction") { sheet = ""; Backend.stopRecording(nameBox.text) }
        else if (k === "merge") { if ((d.picked || []).length < 2) return; sheet = ""; Backend.mergePhotos(d.how || "panorama", d.picked); view.fit() }
        else if (k === "batch") { sheet = ""; Backend.batch(d.action, browseAt) }
        else if (k === "save" || k === "export") {
            if (!saveName.text.trim()) return
            var f = d.format || "png"
            var to = k === "save" ? browseAt + "/" + saveName.text.trim().replace(/\.easel$/i, "") + ".easel"
                                  : browseAt + "/" + saveName.text.trim().replace(/\.(png|jpe?g|webp|tiff?|bmp|psd|ora|svg|pdf|gif|easel)$/i, "") + "." + f
            // a file of that name there already: asked once, in the sheet, before it's written over (it was, without a word)
            if (Backend.fileExists(to) && d.replacing !== to) { sheetData = Object.assign({}, d, { replacing: to }); return }
            sheet = ""
            if (k === "save") { Backend.keepAs(to); if (d.act) replaceDoc(d.act) } else Backend.exportAs(to, 90) }   // (only a picture's own ending comes off: my.photo stays my.photo)
    }
}
