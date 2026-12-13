import QtQuick

// Valhalla › Testing (huginn_gametesting.py): what the game testing tools made. Three pages: Test Runs (frame
// times recorded with Super+Alt+R: the figures, the frame times over the run, one run against another), Bug Reports
// (Super+Alt+B: the picture, the clip, the logs, a note), Windows Builds (an .exe run through Proton: in one Proton
// or all of them, from a fresh prefix or not, and what the logs say went wrong). A list on the left, the one picked
// on the right. And Steam Deck: a build run as a Deck shows it, its picture against 9- and 12-pixel guides, and
// Valve's Deck Verified checklist (huginn_deck.py).
Item {
    id: tp
    property var tt: Backend.testing
    property string tab: "runs"
    property string bugPicked: ""
    property string buildPicked: ""
    property int smoke: 60                     // Windows Builds: close the game after this long (0: when you do)
    property bool fresh: false
    property string proton: ""
    property string deckPicked: ""
    property string deckModel: "lcd"
    property int deckFps: 60
    property bool deckFsr: false
    property bool deckReal: true
    readonly property var deckBuild: (tt.deckBuilds || []).filter(function (b) { return b.id === tp.deckPicked })[0] || (tt.deckBuilds || [])[0] || null
    signal close()
    readonly property color good: Theme.t.successText
    readonly property color hitch: Theme.t.cautionText
    readonly property var bug: (tt.bugs || []).filter(function (b) { return b.path === tp.bugPicked })[0] || (tt.bugs || [])[0] || null
    readonly property var build: (tt.builds || []).filter(function (b) { return b.id === tp.buildPicked })[0] || (tt.builds || [])[0] || null
    function secs(s) { s = Math.round(s || 0); return s >= 60 ? Math.floor(s / 60) + " min" + (s % 60 ? " " + (s % 60) + " s" : "") : s + " s" }
    function clock(s) { return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2) }
    function num(v, d) { return v === undefined || v === null ? "–" : Number(v).toFixed(d === undefined ? 1 : d).replace(/\.0+$/, "") }
    function pickFirst() { if ((tt.runs || []).length && !tt.run.path) tt.pick(tt.runs[0].path) }
    Connections { target: tp.tt; function onChanged() { tp.pickFirst() } }
    Component.onCompleted: pickFirst()
    // previews and banners: "testing", "testing:runs:<path>", "testing:bugs:<folder>", "testing:builds"
    function go(page) {
        var bits = page.split(":"), what = bits[1] || "runs", rest = bits.slice(2).join(":")
        tab = what === "bugs" || what === "builds" || what === "deck" ? what : "runs"
        if (tab === "runs" && rest) tt.pick(rest)
        if (tab === "bugs" && rest) bugPicked = rest
        if (tab === "builds" && rest) buildPicked = rest
        if (tab === "deck" && rest) deckPicked = rest
    }

    component Card: Rectangle { radius: 16; color: Theme.t.island; border.width: 1; border.color: Theme.t.islandLine }
    component Tile: Rectangle {
        id: tile
        property string big: ""
        property string small: ""
        property string vs: ""
        property var better: null
        width: Math.max(104, (parent.width - 40) / 6); height: vs !== "" ? 78 : 64; radius: 12; color: Theme.t.hover
        Column { x: 12; y: 9; width: parent.width - 24; spacing: 1
            Label { text: tile.big; font.pixelSize: 21; font.weight: Font.DemiBold }
            Label { text: tile.small; font.pixelSize: 11; secondary: true; width: parent.width; elide: Text.ElideRight }
            Label { visible: tile.vs !== ""; text: tile.vs; font.pixelSize: 11; font.weight: Font.Medium
                color: tile.better === true ? tp.good : tile.better === false ? Theme.t.danger : Theme.t.text_secondary } }
    }
    component Chip: Rectangle {
        property string text: ""
        property color ink: Theme.t.text_secondary
        width: chipLabel.width + 16; height: 22; radius: 11; color: Qt.rgba(ink.r, ink.g, ink.b, 0.14)
        Label { id: chipLabel; anchors.centerIn: parent; text: parent.text; font.pixelSize: 11; font.weight: Font.Medium; color: parent.ink }
    }
    component Empty: Column {
        property string title: ""
        property string body: ""
        default property alias buttons: btnRow.data
        anchors.centerIn: parent; width: Math.min(parent.width - 80, 460); spacing: 10
        Glyph { anchors.horizontalCenter: parent.horizontalCenter; name: "bug"; size: 34; ink: Theme.t.text_secondary }
        Label { anchors.horizontalCenter: parent.horizontalCenter; text: parent.title; font.pixelSize: 17; font.weight: Font.DemiBold }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 13; text: parent.body }
        Row { id: btnRow; anchors.horizontalCenter: parent.horizontalCenter; spacing: 8; topPadding: 6 }
    }

    // ---------------- the three pages, as one island of tabs
    Row {
        id: tabs; anchors.horizontalCenter: parent.horizontalCenter; y: 0; spacing: 4; z: 2
        Repeater { model: [["runs", "Test Runs", "gauge"], ["bugs", "Bug Reports", "bug"], ["builds", "Windows Builds", "window"], ["deck", "Steam Deck", "gamepad"]]
            Pressable { id: tb; required property var modelData; readonly property bool on: tp.tab === modelData[0]; objectName: "tab_" + modelData[0]
                width: tbRow.width + 26; height: 34; radius: 12; color: on ? Theme.t.accent : hovered ? Theme.t.hover : Theme.t.island
                border.width: on ? 0 : 1; border.color: Theme.t.islandLine; onClicked: tp.tab = modelData[0]
                Row { id: tbRow; anchors.centerIn: parent; spacing: 7
                    Glyph { name: tb.modelData[2]; size: 15; ink: tb.on ? Theme.t.onAccent : Theme.t.icon; anchors.verticalCenter: parent.verticalCenter }
                    Label { text: tb.modelData[1]; font.pixelSize: 13; font.weight: tb.on ? Font.DemiBold : Font.Medium; color: tb.on ? Theme.t.onAccent : Theme.t.text; anchors.verticalCenter: parent.verticalCenter } } } }
    }

    // ======================================================================= Test Runs
    Item {
        id: runsPage; objectName: "runsPage"; visible: tp.tab === "runs"; anchors { fill: parent; topMargin: 48 }
        readonly property var r: tp.tt.run || ({})
        readonly property var o: tp.tt.other || ({})
        readonly property bool comparing: !!o.path
        function cmp(key) { var c = (tp.tt.comparison || []).filter(function (x) { return x.key === key })[0]; return c || null }
        function vsWords(key, unit) {
            var c = cmp(key); if (!c) return ""
            var rate = key === "fps" || key === "low1" || key === "low01"
            return "vs " + tp.num(c.a) + unit + "   " + (c.change > 0 ? "+" : "") + tp.num(c.change) + (rate ? "%" : unit)
        }
        Empty { visible: !(tp.tt.runs || []).length; title: "No test runs yet"
            body: "While a game plays, press Super+Alt+R (or Record a Test Run in the game bar, Super+G), play the part you want to measure, and press it again. "
                  + "Every frame's time is kept, with the graphics card's and processor's readings, in Documents › Game Tests. MangoHud's logs open here too."
            Btn { text: "Open a Log…"; onClicked: Picker.open("Open a record of frame times", [["Frame times", "*.csv"]], function (p) { if (p.length) tp.tt.addRun(p[0]) }) } }
        Card { id: runList; visible: (tp.tt.runs || []).length > 0; width: 280; anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            ListView { id: rl; objectName: "runList"; anchors { fill: parent; margins: 8; bottomMargin: 48 } clip: true; spacing: 4; model: tp.tt.runs || []; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: rr; required property var modelData; readonly property bool on: runsPage.r.path === modelData.path
                    readonly property bool other: runsPage.o.path === modelData.path
                    width: rl.width; height: 58; radius: 12; color: on ? Theme.t.accent : other ? Qt.rgba(Theme.t.glowB.r, Theme.t.glowB.g, Theme.t.glowB.b, 0.22) : hovered ? Theme.t.hover : "transparent"
                    onClicked: tp.tt.pick(modelData.path)
                    Label { x: 12; y: 9; width: parent.width - 24; elide: Text.ElideRight; text: rr.modelData.name; font.weight: Font.DemiBold; color: rr.on ? Theme.t.onAccent : Theme.t.text }
                    Label { x: 12; y: 31; width: parent.width - 24; elide: Text.ElideRight; font.pixelSize: 11; color: rr.on ? Theme.t.onAccent : Theme.t.text_secondary
                        text: rr.modelData.whenWords + "  ·  " + tp.num(rr.modelData.fps) + " fps, 1% low " + tp.num(rr.modelData.low1, 0) + "  ·  " + tp.secs(rr.modelData.seconds) } } }
            Row { anchors { left: parent.left; leftMargin: 10; bottom: parent.bottom; bottomMargin: 10 } spacing: 6
                Btn { text: "Open a Log…"; onClicked: Picker.open("Open a record of frame times", [["Frame times", "*.csv"]], function (p) { if (p.length) tp.tt.addRun(p[0]) }) }
                Btn { text: "Show Folder"; onClicked: tp.tt.open(tp.tt.runsFolder) } } }
        Card { id: runDetail; objectName: "runDetail"; visible: runList.visible && !!runsPage.r.path; anchors { left: runList.right; leftMargin: 12; right: parent.right; top: parent.top; bottom: parent.bottom }
            Flickable { anchors.fill: parent; contentHeight: rd.height + 40; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: rd; x: 20; y: 18; width: parent.width - 40; spacing: 14
                    Item { width: parent.width; height: 46
                        Label { text: runsPage.r.name || ""; font.pixelSize: 19; font.weight: Font.DemiBold; width: parent.width - actions.width - 12; elide: Text.ElideRight }
                        Label { y: 26; secondary: true; font.pixelSize: 12; width: parent.width - actions.width - 12; elide: Text.ElideRight
                            text: (runsPage.r.whenWords || "") + "  ·  " + tp.secs(runsPage.r.seconds) + "  ·  " + (runsPage.r.frames || 0).toLocaleString(Qt.locale(), "f", 0) + " frames"
                                  + (runsPage.comparing ? "    against " + runsPage.o.whenWords : "") }
                        Row { id: actions; anchors.right: parent.right; spacing: 6
                            Btn { objectName: "compareBtn"; text: runsPage.comparing ? "Stop Comparing" : "Compare With…"; visible: runsPage.comparing || (tp.tt.runs || []).length > 1
                                onClicked: runsPage.comparing ? tp.tt.compareWith("") : (cmpMenu.visible = !cmpMenu.visible) }
                            Btn { text: "Move to Trash"; danger: true; onClicked: tp.tt.trashRun(runsPage.r.path) } } }
                    Flow { width: parent.width; spacing: 8
                        Tile { objectName: "tileFps"; big: tp.num(runsPage.r.fps); small: "fps on average"; vs: runsPage.vsWords("fps", ""); better: runsPage.cmp("fps") ? runsPage.cmp("fps").better : null }
                        Tile { big: tp.num(runsPage.r.low1); small: "1% low"; vs: runsPage.vsWords("low1", ""); better: runsPage.cmp("low1") ? runsPage.cmp("low1").better : null }
                        Tile { big: tp.num(runsPage.r.low01); small: "0.1% low"; vs: runsPage.vsWords("low01", ""); better: runsPage.cmp("low01") ? runsPage.cmp("low01").better : null }
                        Tile { big: tp.num(runsPage.r.median) + " ms"; small: "the usual frame"; vs: runsPage.vsWords("median", " ms"); better: runsPage.cmp("median") ? runsPage.cmp("median").better : null }
                        Tile { big: tp.num(runsPage.r.worst, 0) + " ms"; small: "the longest"; vs: runsPage.vsWords("worst", " ms"); better: runsPage.cmp("worst") ? runsPage.cmp("worst").better : null }
                        Tile { big: String(runsPage.r.hitches || 0); small: (runsPage.r.hitches === 1 ? "hitch, " : "hitches, ") + tp.num(runsPage.r.hitchesPerMin) + "/min"; vs: runsPage.vsWords("hitchesPerMin", "/min"); better: runsPage.cmp("hitchesPerMin") ? runsPage.cmp("hitchesPerMin").better : null } }
                    // the frame times over the whole run (each point the longest of its moment)
                    Rectangle { objectName: "runChart"; width: parent.width; height: 220; radius: 12; color: Theme.t.hover
                        Canvas { id: chart; anchors { fill: parent; leftMargin: 44; rightMargin: 14; topMargin: 14; bottomMargin: 26 }
                            property var a: runsPage.r.graph || []
                            property var b: runsPage.o.graph || []
                            readonly property real ceilMs: { var m = 20; for (var i = 0; i < a.length; i++) m = Math.max(m, a[i]); for (var k = 0; k < b.length; k++) m = Math.max(m, b[k]); return Math.min(Math.ceil(m * 1.1 / 10) * 10, 250) }
                            onAChanged: requestPaint(); onBChanged: requestPaint(); onWidthChanged: requestPaint(); onCeilMsChanged: requestPaint()
                            function py(ms) { return height - Math.min(1, ms / ceilMs) * height }
                            onPaint: {
                                var c = getContext("2d"); c.reset()
                                c.strokeStyle = Qt.rgba(Theme.t.text.r, Theme.t.text.g, Theme.t.text.b, 0.16); c.lineWidth = 1
                                var lines = [[16.7, ""], [33.3, ""], [50, ""], [100, ""]]
                                for (var g = 0; g < lines.length; g++) if (lines[g][0] < ceilMs) { c.beginPath(); c.setLineDash([3, 4]); c.moveTo(0, Math.round(py(lines[g][0])) + 0.5); c.lineTo(width, Math.round(py(lines[g][0])) + 0.5); c.stroke() }
                                c.setLineDash([])
                                function draw(v, ink, fill) {
                                    if (!v.length) return
                                    c.beginPath(); c.moveTo(0, py(v[0]))
                                    for (var i = 1; i < v.length; i++) c.lineTo(i / (v.length - 1) * width, py(v[i]))
                                    if (fill) { c.lineTo(width, height); c.lineTo(0, height); c.closePath(); c.fillStyle = Qt.rgba(ink.r, ink.g, ink.b, 0.16); c.fill()
                                                c.beginPath(); c.moveTo(0, py(v[0])); for (var j = 1; j < v.length; j++) c.lineTo(j / (v.length - 1) * width, py(v[j])) }
                                    c.strokeStyle = ink; c.lineWidth = 1.5; c.stroke()
                                }
                                draw(b, Theme.t.glowB, false)
                                draw(a, Theme.t.accent, true)
                                var hl = runsPage.r.hitchLine || 0
                                if (hl > 0 && hl < ceilMs) { c.strokeStyle = tp.hitch; c.globalAlpha = 0.7; c.setLineDash([6, 4]); c.beginPath(); c.moveTo(0, py(hl)); c.lineTo(width, py(hl)); c.stroke(); c.setLineDash([]); c.globalAlpha = 1 }
                            } }
                        Repeater { model: [16.7, 33.3, 50, 100]
                            Label { required property var modelData; visible: modelData < chart.ceilMs; x: 8; y: chart.y + chart.py(modelData) - 7; font.pixelSize: 10; secondary: true
                                text: Math.round(1000 / modelData) + "/s" } }
                        Row { anchors { left: parent.left; leftMargin: 44; bottom: parent.bottom; bottomMargin: 6 } spacing: 14
                            Label { font.pixelSize: 10; secondary: true; text: "Frame time over the run, the longest of each moment" }
                            Row { spacing: 5; visible: runsPage.comparing
                                Rectangle { width: 14; height: 3; radius: 1.5; color: Theme.t.glowB; anchors.verticalCenter: parent.verticalCenter }
                                Label { font.pixelSize: 10; secondary: true; text: runsPage.o.whenWords || "" } }
                            Row { spacing: 5
                                Rectangle { width: 14; height: 2; color: tp.hitch; anchors.verticalCenter: parent.verticalCenter }
                                Label { font.pixelSize: 10; secondary: true; text: "above it: a hitch" } } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                        text: [runsPage.r.gpuLoad !== null && runsPage.r.gpuLoad !== undefined ? "Graphics card " + runsPage.r.gpuLoad + "% busy on average" + (runsPage.r.gpuTemp ? ", up to " + runsPage.r.gpuTemp + "°C" : "") : "",
                               runsPage.r.vram ? runsPage.r.vram + " GB of video memory at most" : "",
                               runsPage.r.cpuLoad !== null && runsPage.r.cpuLoad !== undefined ? "processor " + runsPage.r.cpuLoad + "% busy" : "",
                               runsPage.r.steady !== undefined ? runsPage.r.steady + "% of frames close to the usual one" : ""].filter(Boolean).join("  ·  ") }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: [runsPage.r.gpu, runsPage.r.cpu, runsPage.r.os, runsPage.r.kernel ? "Linux " + runsPage.r.kernel : ""].filter(Boolean).join("  ·  ") }
                    Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true
                        text: "The 1% low is the frame rate of the slowest 1% of frames. A hitch is a frame that took more than twice as long as the usual one." } } }
            // the other runs to compare with: the same game's first
            Rectangle { id: cmpMenu; objectName: "cmpMenu"; visible: false; z: 5; anchors { right: parent.right; rightMargin: 18; top: parent.top; topMargin: 58 } width: 300
                height: Math.min(320, cmpList.contentHeight + 16); radius: 14; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                ListView { id: cmpList; anchors { fill: parent; margins: 8 } clip: true
                    model: (tp.tt.runs || []).filter(function (x) { return x.path !== runsPage.r.path }).sort(function (x, y) { return (y.name === runsPage.r.name) - (x.name === runsPage.r.name) })
                    delegate: Pressable { required property var modelData; width: cmpList.width; height: 44; radius: 10; color: hovered ? Theme.t.hover : "transparent"
                        onClicked: { tp.tt.compareWith(modelData.path); cmpMenu.visible = false }
                        Label { x: 10; y: 6; width: parent.width - 20; elide: Text.ElideRight; text: parent.modelData.name + "  ·  " + parent.modelData.whenWords; font.pixelSize: 12 }
                        Label { x: 10; y: 24; font.pixelSize: 11; secondary: true; text: tp.num(parent.modelData.fps) + " fps, 1% low " + tp.num(parent.modelData.low1, 0) } } } } }
    }

    // ======================================================================= Bug Reports
    Item {
        id: bugsPage; objectName: "bugsPage"; visible: tp.tab === "bugs"; anchors { fill: parent; topMargin: 48 }
        Empty { visible: !(tp.tt.bugs || []).length; title: "No bug reports yet"
            body: "When something goes wrong in a game, press Super+Alt+B (or Capture a Bug in the game bar, Super+G). The game's screen, its logs, its frame times and "
                  + "this computer's details go in one folder in Documents › Bug Reports, with a .zip to attach. Turn on Keep the Last 30 Seconds in the game bar to add a clip of what led up to it." }
        Card { id: bugList; visible: (tp.tt.bugs || []).length > 0; width: 280; anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            ListView { id: bl; objectName: "bugList"; anchors { fill: parent; margins: 8; bottomMargin: 48 } clip: true; spacing: 4; model: tp.tt.bugs || []; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: br; required property var modelData; readonly property bool on: tp.bug && tp.bug.path === modelData.path
                    width: bl.width; height: 64; radius: 12; color: on ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"; onClicked: tp.bugPicked = modelData.path
                    Label { x: 12; y: 8; width: parent.width - 24; elide: Text.ElideRight; text: br.modelData.app + (br.modelData.kind === "crash" ? " crashed" : ""); font.weight: Font.DemiBold
                        color: br.on ? Theme.t.onAccent : br.modelData.kind === "crash" ? Theme.t.danger : Theme.t.text }
                    Label { x: 12; y: 27; width: parent.width - 24; elide: Text.ElideRight; font.pixelSize: 11; color: br.on ? Theme.t.onAccent : Theme.t.text_secondary
                        text: [br.modelData.whenWords, br.modelData.clip ? br.modelData.seconds + " s clip" : "", br.modelData.logs.length ? br.modelData.logs.length + (br.modelData.logs.length === 1 ? " log" : " logs") : ""].filter(Boolean).join("  ·  ") }
                    Label { x: 12; y: 43; width: parent.width - 24; elide: Text.ElideRight; font.pixelSize: 11; font.italic: true; color: br.on ? Theme.t.onAccent : Theme.t.text_secondary
                        text: br.modelData.note ? br.modelData.note.split("\n")[0] : br.modelData.headline ? br.modelData.headline.replace(/^Crashed /, "") : "No note yet" } } }
            Btn { anchors { left: parent.left; leftMargin: 10; bottom: parent.bottom; bottomMargin: 10 } text: "Show Folder"; onClicked: tp.tt.open(tp.tt.bugsFolder) } }
        Card { objectName: "bugDetail"; visible: bugList.visible && !!tp.bug; anchors { left: bugList.right; leftMargin: 12; right: parent.right; top: parent.top; bottom: parent.bottom }
            Flickable { anchors.fill: parent; contentHeight: bd.height + 40; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: bd; x: 20; y: 18; width: parent.width - 40; spacing: 12
                    Item { width: parent.width; height: 46
                        Label { text: tp.bug ? tp.bug.app : ""; font.pixelSize: 19; font.weight: Font.DemiBold; width: parent.width - bugActs.width - 12; elide: Text.ElideRight }
                        Label { y: 26; secondary: true; font.pixelSize: 12; width: parent.width - bugActs.width - 12; elide: Text.ElideRight
                            text: tp.bug ? [tp.bug.headline || "", tp.bug.whenWords, tp.bug.proton ? "through " + tp.bug.proton : ""].filter(Boolean).join("  ·  ") : "" }
                        Row { id: bugActs; anchors.right: parent.right; spacing: 6
                            Btn { objectName: "bugToForge"; visible: !!tp.bug && !!tp.bug.project; text: "Open in Forge"; primary: true; onClicked: tp.tt.openInForge(tp.bug.path) }
                            Btn { visible: !!tp.bug && tp.bug.clip !== ""; text: "Play the Clip"; onClicked: tp.tt.open(tp.bug.clip) }
                            Btn { text: "Show the .zip"; onClicked: tp.tt.open(tp.bug.path.replace(/\/[^\/]*$/, "")) }
                            Btn { text: "Move to Trash"; danger: true; onClicked: tp.tt.trashBug(tp.bug.path) } } }
                    Rectangle { width: parent.width; height: Math.round(width * 9 / 16); radius: 12; color: "#14181E"; clip: true
                        Image { anchors.fill: parent; source: tp.bug ? tp.bug.picture : ""; fillMode: Image.PreserveAspectFit; asynchronous: true; sourceSize.width: 1280 }
                        Label { visible: !tp.bug || !tp.bug.picture; anchors.centerIn: parent; color: "#8A94A0"; font.pixelSize: 12; text: "No picture of the screen in this one" }
                        Chip { visible: !!tp.bug && !!tp.bug.clip; anchors { left: parent.left; bottom: parent.bottom; margins: 10 } ink: "#FFFFFF"; text: "▶  the last " + (tp.bug ? tp.bug.seconds : 0) + " seconds" } }
                    Flow { width: parent.width; spacing: 6
                        Chip { visible: !!tp.bug && !!tp.bug.frames && tp.bug.frames.fps > 0; text: tp.bug && tp.bug.frames ? tp.num(tp.bug.frames.fps) + " fps, 1% low " + tp.num(tp.bug.frames.low1, 0) : "" }
                        Chip { visible: !!tp.bug && !!tp.bug.frames && tp.bug.frames.hitches > 0; ink: tp.hitch; text: tp.bug && tp.bug.frames ? tp.bug.frames.hitches + (tp.bug.frames.hitches === 1 ? " hitch" : " hitches") + " in the last half minute" : "" }
                        Repeater { model: tp.bug ? tp.bug.logs : []
                            Pressable { required property var modelData; width: lgRow.width + 18; height: 26; radius: 13; color: hovered ? Theme.t.hover : Theme.t.group; onClicked: tp.tt.open(modelData.path)
                                Row { id: lgRow; anchors.centerIn: parent; spacing: 5
                                    Glyph { name: "doc"; size: 13; ink: Theme.t.icon; anchors.verticalCenter: parent.verticalCenter }
                                    Label { text: parent.parent.modelData.name; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter } } } }
                        Pressable { visible: !!tp.bug && tp.bug.system !== ""; width: sysRow.width + 18; height: 26; radius: 13; color: hovered ? Theme.t.hover : Theme.t.group; onClicked: tp.tt.open(tp.bug.system)
                            Row { id: sysRow; anchors.centerIn: parent; spacing: 5
                                Glyph { name: "cpu"; size: 13; ink: Theme.t.icon; anchors.verticalCenter: parent.verticalCenter }
                                Label { text: "system.txt"; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter } } } }
                    Label { text: "What went wrong"; font.weight: Font.DemiBold }
                    TextBox { id: noteBox; objectName: "noteBox"; width: parent.width; lines: 4; placeholder: "What you were doing, what you expected, and what happened instead"
                        property string forPath: ""
                        Connections { target: tp; function onBugChanged() { if (tp.bug && noteBox.forPath !== tp.bug.path) { noteBox.forPath = tp.bug.path; noteBox.many = tp.bug.note || "" } } }
                        Component.onCompleted: if (tp.bug) { forPath = tp.bug.path; many = tp.bug.note || "" } }
                    Row { spacing: 8
                        Btn { objectName: "saveNote"; primary: true; text: "Save the Note"; onClicked: tp.tt.setNote(tp.bug.path, noteBox.many) }
                        Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11; text: "It goes in the .zip as note.txt." } } } } }
    }

    // ======================================================================= Windows Builds
    Item {
        id: buildsPage; objectName: "buildsPage"; visible: tp.tab === "builds"; anchors { fill: parent; topMargin: 48 }
        readonly property var t: tp.tt.testing || ({})
        readonly property bool busy: !!t.what && t.what !== "deck"
        Empty { visible: !(tp.tt.builds || []).length; title: "No Windows builds yet"
            body: "Most Linux and Steam Deck players run the Windows build of a game, through Proton. Test yours the way they will: add its .exe here, "
                  + "or use Test in Proton in Forge's Build menu for a Godot or Unreal project's Windows build."
            Btn { primary: true; text: "Add a Windows Build…"; onClicked: Picker.open("A Windows build of your game", [["Windows programs", "*.exe *.EXE"]], function (p) { if (p.length) tp.tt.addBuild(p[0]) }) } }
        Card { id: buildList; visible: (tp.tt.builds || []).length > 0; width: 280; anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            ListView { id: bul; objectName: "buildList"; anchors { fill: parent; margins: 8; bottomMargin: 48 } clip: true; spacing: 4; model: tp.tt.builds || []; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: bb; required property var modelData; readonly property bool on: tp.build && tp.build.id === modelData.id
                    width: bul.width; height: 58; radius: 12; color: on ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"; onClicked: tp.buildPicked = modelData.id
                    Rectangle { x: 12; y: 13; width: 8; height: 8; radius: 4
                        color: bb.modelData.last === "passed" || bb.modelData.last === "closed" ? tp.good : bb.modelData.last === "crashed" || bb.modelData.last === "failed" || bb.modelData.last === "ended" ? Theme.t.danger : Theme.t.text_secondary }
                    Label { x: 28; y: 8; width: parent.width - 40; elide: Text.ElideRight; text: bb.modelData.name + ".exe"; font.weight: Font.DemiBold; color: bb.on ? Theme.t.onAccent : Theme.t.text }
                    Label { x: 28; y: 30; width: parent.width - 40; elide: Text.ElideRight; font.pixelSize: 11; color: bb.on ? Theme.t.onAccent : Theme.t.text_secondary
                        text: bb.modelData.lastWords + (bb.modelData.lastWhen ? "  ·  " + bb.modelData.lastWhen : "") } } }
            Btn { anchors { left: parent.left; leftMargin: 10; bottom: parent.bottom; bottomMargin: 10 } text: "Add a Windows Build…"
                onClicked: Picker.open("A Windows build of your game", [["Windows programs", "*.exe *.EXE"]], function (p) { if (p.length) tp.tt.addBuild(p[0]) }) } }
        Card { objectName: "buildDetail"; visible: buildList.visible && !!tp.build; anchors { left: buildList.right; leftMargin: 12; right: parent.right; top: parent.top; bottom: parent.bottom }
            Flickable { anchors.fill: parent; contentHeight: bdc.height + 40; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: bdc; x: 20; y: 18; width: parent.width - 40; spacing: 14
                    Column { width: parent.width; spacing: 3
                        Label { text: tp.build ? tp.build.name + ".exe" : ""; font.pixelSize: 19; font.weight: Font.DemiBold; width: parent.width; elide: Text.ElideRight }
                        Label { width: parent.width; elide: Text.ElideMiddle; secondary: true; font.pixelSize: 11; text: tp.build ? tp.build.folder : "" }
                        Label { visible: !!tp.build && !tp.build.there; color: Theme.t.danger; font.pixelSize: 12; text: "The build isn't there now. Export or package it again." } }
                    // how to run it
                    Rectangle { width: parent.width; height: howCol.height + 28; radius: 12; color: Theme.t.hover
                        Column { id: howCol; x: 14; y: 14; width: parent.width - 28; spacing: 12
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Proton" }
                                Repeater { model: (tp.tt.protons || []).slice(0, 4)
                                    Pressable { required property var modelData; readonly property bool on: (tp.proton || ((tp.tt.protons || [])[0] || {}).id) === modelData.id
                                        width: prLabel.width + 22; height: 30; radius: 10; color: on ? Theme.t.accent : hovered ? Theme.t.island : "transparent"; border.width: on ? 0 : 1; border.color: Theme.t.islandLine
                                        onClicked: tp.proton = modelData.id
                                        Label { id: prLabel; anchors.centerIn: parent; text: parent.modelData.name; font.pixelSize: 12; color: parent.on ? Theme.t.onAccent : Theme.t.text } } }
                                Label { visible: !(tp.tt.protons || []).length; anchors.verticalCenter: parent.verticalCenter; color: Theme.t.danger; font.pixelSize: 12
                                    text: "None installed: Proton comes with Steam, or get GE-Proton (above)" } }
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Close it after" }
                                Repeater { model: [[60, "1 minute"], [300, "5 minutes"], [0, "Don't, I'll play"]]
                                    Pressable { required property var modelData; readonly property bool on: tp.smoke === modelData[0]
                                        width: smLabel.width + 22; height: 30; radius: 10; color: on ? Theme.t.accent : hovered ? Theme.t.island : "transparent"; border.width: on ? 0 : 1; border.color: Theme.t.islandLine
                                        onClicked: tp.smoke = modelData[0]
                                        Label { id: smLabel; anchors.centerIn: parent; text: parent.modelData[1]; font.pixelSize: 12; color: parent.on ? Theme.t.onAccent : Theme.t.text } } } }
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Fresh prefix" }
                                Toggle { on: tp.fresh; onToggled: function (v) { tp.fresh = v }; anchors.verticalCenter: parent.verticalCenter }
                                Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11; width: howCol.width - 180; wrapMode: Text.WordWrap
                                    text: tp.fresh ? "An empty Windows, as a first-time player has; thrown away after." : "Its own prefix, kept between runs, as a returning player has." } }
                            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                                text: tp.smoke > 0 ? "It passes if it's still running after " + (tp.smoke >= 60 ? tp.smoke / 60 + (tp.smoke === 60 ? " minute" : " minutes") : tp.smoke + " seconds") + ": it started, loaded and didn't fall over."
                                                   : "It runs until you close it; the run is kept with what Proton's log says." }
                            Row { spacing: 8
                                Btn { objectName: "testBtn"; primary: true; visible: !buildsPage.busy; text: "Test in Proton"; enabled: !!tp.build && tp.build.there && !buildsPage.t.what
                                    onClicked: tp.tt.test(tp.build.exe, tp.proton, tp.fresh, tp.smoke) }
                                Btn { visible: !buildsPage.busy && (tp.tt.protons || []).length > 1; text: "Test in Every Proton"; enabled: !!tp.build && tp.build.there && !buildsPage.t.what
                                    onClicked: tp.tt.testEvery(tp.build.exe, tp.smoke || 60) }
                                Btn { visible: buildsPage.busy; danger: true; text: "Stop"; onClicked: tp.tt.stopTest() }
                                Label { visible: buildsPage.busy; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12
                                    text: "Testing in " + (buildsPage.t.proton || "Proton") + "  " + tp.clock(buildsPage.t.seconds || 0) } } } }
                    // what it's saying, while it runs
                    Rectangle { objectName: "testOutput"; visible: buildsPage.busy; width: parent.width; height: outCol.height + 20; radius: 12; color: "#14181E"
                        Column { id: outCol; x: 12; y: 10; width: parent.width - 24; spacing: 2
                            Repeater { model: buildsPage.t.lines || []
                                Text { required property var modelData; width: outCol.width; elide: Text.ElideRight; text: modelData; color: "#C9D1DA"; font.family: Theme.t.fontMono; font.pixelSize: 11 } } } }
                    Label { visible: !!tp.build && tp.build.runs.length > 0; text: "Runs"; font.weight: Font.DemiBold }
                    Repeater { model: tp.build ? tp.build.runs : []
                        Rectangle { id: run; required property var modelData; width: bdc.width; height: runCol.height + 20; radius: 12; color: Theme.t.hover
                            readonly property color ink: modelData.outcome === "passed" || modelData.outcome === "closed" ? tp.good : modelData.outcome === "running" || modelData.outcome === "stopped" ? Theme.t.text_secondary : Theme.t.danger
                            Column { id: runCol; x: 14; y: 10; width: parent.width - 28; spacing: 6
                                Item { width: parent.width; height: 22
                                    Chip { id: oc; ink: run.ink; text: run.modelData.words }
                                    Label { anchors { left: oc.right; leftMargin: 10; verticalCenter: oc.verticalCenter } font.pixelSize: 12; width: parent.width - oc.width - 120; elide: Text.ElideRight
                                        text: run.modelData.proton + (run.modelData.fresh ? ", fresh prefix" : "") + "  ·  " + run.modelData.whenWords }
                                    Pressable { visible: !!run.modelData.dir; anchors.right: parent.right; width: 92; height: 22; radius: 11; color: hovered ? Theme.t.island : "transparent"; onClicked: tp.tt.open(run.modelData.dir)
                                        Label { anchors.centerIn: parent; text: "Show Logs"; font.pixelSize: 11; color: Theme.t.accent } } }
                                Repeater { model: run.modelData.findings
                                    Column { required property var modelData; width: runCol.width; spacing: 2
                                        Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12; font.weight: Font.Medium; text: "•  " + modelData.text }
                                        Label { visible: modelData.hint !== ""; width: parent.width; leftPadding: 14; wrapMode: Text.WordWrap; font.pixelSize: 11; secondary: true; text: modelData.hint } } } } } } } } }
    }

    // ======================================================================= Steam Deck
    Item {
        id: deckPage; objectName: "deckPage"; visible: tp.tab === "deck"; anchors { fill: parent; topMargin: 48 }
        readonly property var t: tp.tt.testing || ({})
        readonly property bool busy: t.what === "deck"
        readonly property var b: tp.deckBuild
        readonly property var model: (tp.tt.deckModels || []).filter(function (m) { return m.id === tp.deckModel })[0] || ({ fps: [60, 40, 30], hz: 60 })
        function addBuild() { Picker.open("A build of your game", [["Games", "*.exe *.EXE *.x86_64 *.x86 *.sh *"]], function (p) { if (p.length) tp.tt.addDeckBuild(p[0]) }) }
        component Pill: Pressable {
            id: pl
            property string text: ""
            property bool on: false
            width: plLabel.width + 22; height: 30; radius: 10; color: on ? Theme.t.accent : hovered ? Theme.t.island : "transparent"; border.width: on ? 0 : 1; border.color: Theme.t.islandLine
            Label { id: plLabel; anchors.centerIn: parent; text: pl.text; font.pixelSize: 12; color: pl.on ? Theme.t.onAccent : Theme.t.text }
        }
        Empty { visible: !(tp.tt.deckBuilds || []).length; title: "Nothing to check for the Steam Deck yet"
            body: "Add a build of your game (a Windows .exe, or a Linux one), or use Run as a Steam Deck in Forge's Build menu. It runs at the Deck's 1280×800 and frame rates, "
                  + "as big as a Deck's screen, and Valve's Deck Verified checklist keeps your answers."
            Btn { primary: true; text: "Add a Build…"; onClicked: deckPage.addBuild() } }
        Card { id: deckList; visible: (tp.tt.deckBuilds || []).length > 0; width: 280; anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            ListView { id: dl; objectName: "deckList"; anchors { fill: parent; margins: 8; bottomMargin: 48 } clip: true; spacing: 4; model: tp.tt.deckBuilds || []; boundsBehavior: Flickable.StopAtBounds
                delegate: Pressable { id: dr; required property var modelData; readonly property bool on: !!deckPage.b && deckPage.b.id === modelData.id
                    readonly property color ink: modelData.verdict.kind === "verified" ? tp.good : modelData.verdict.kind === "open" ? Theme.t.text_secondary : modelData.verdict.kind === "playable" ? tp.hitch : Theme.t.danger
                    width: dl.width; height: 58; radius: 12; color: on ? Theme.t.accent : hovered ? Theme.t.hover : "transparent"; onClicked: tp.deckPicked = modelData.id
                    Rectangle { x: 12; y: 13; width: 8; height: 8; radius: 4; color: dr.on ? Theme.t.onAccent : dr.ink }
                    Label { x: 28; y: 8; width: parent.width - 40; elide: Text.ElideRight; text: dr.modelData.name; font.weight: Font.DemiBold; color: dr.on ? Theme.t.onAccent : Theme.t.text }
                    Label { x: 28; y: 30; width: parent.width - 40; elide: Text.ElideRight; font.pixelSize: 11; color: dr.on ? Theme.t.onAccent : Theme.t.text_secondary
                        text: (dr.modelData.kind === "windows" ? "Windows, through Proton" : "Linux") + "  ·  " + dr.modelData.verdict.done + " of " + dr.modelData.verdict.of + " checked" } } }
            Btn { anchors { left: parent.left; leftMargin: 10; bottom: parent.bottom; bottomMargin: 10 } text: "Add a Build…"; onClicked: deckPage.addBuild() } }
        Card { objectName: "deckDetail"; visible: deckList.visible && !!deckPage.b; anchors { left: deckList.right; leftMargin: 12; right: parent.right; top: parent.top; bottom: parent.bottom }
            Flickable { objectName: "deckFlick"; anchors.fill: parent; contentHeight: dc.height + 40; clip: true; boundsBehavior: Flickable.StopAtBounds
                Column { id: dc; x: 20; y: 18; width: parent.width - 40; spacing: 14
                    Item { width: parent.width; height: 46
                        Label { text: deckPage.b ? deckPage.b.name : ""; font.pixelSize: 19; font.weight: Font.DemiBold; width: parent.width - copyBtn.width - 12; elide: Text.ElideRight }
                        Label { y: 26; width: parent.width - copyBtn.width - 12; elide: Text.ElideMiddle; secondary: true; font.pixelSize: 11; text: deckPage.b ? deckPage.b.target : "" }
                        Btn { id: copyBtn; objectName: "copyChecklist"; anchors.right: parent.right; text: "Copy the Checklist"; onClicked: tp.tt.copyChecklist(deckPage.b.id) } }
                    // what the answers come to
                    Rectangle { objectName: "deckVerdict"; width: parent.width; height: vLabel.height + 24; radius: 12
                        readonly property string kind: deckPage.b ? deckPage.b.verdict.kind : "open"
                        readonly property color ink: kind === "verified" ? tp.good : kind === "playable" ? tp.hitch : kind === "unsupported" ? Theme.t.danger : Theme.t.text_secondary
                        color: Qt.rgba(ink.r, ink.g, ink.b, 0.13)
                        Glyph { x: 14; anchors.verticalCenter: parent.verticalCenter; name: parent.kind === "verified" ? "okcircle" : parent.kind === "open" ? "info" : "warning"; size: 18; ink: parent.ink }
                        Label { id: vLabel; x: 42; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 56; wrapMode: Text.WordWrap; font.pixelSize: 13; font.weight: Font.Medium
                            text: deckPage.b ? deckPage.b.verdict.words : "" } }
                    // how to run it
                    Rectangle { width: parent.width; height: runCol.height + 28; radius: 12; color: Theme.t.hover
                        Column { id: runCol; x: 14; y: 14; width: parent.width - 28; spacing: 12
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Deck" }
                                Repeater { model: tp.tt.deckModels || []
                                    Pill { required property var modelData; text: modelData.name.replace("Steam Deck ", "") + " · " + modelData.hz + " Hz"; on: tp.deckModel === modelData.id
                                        onClicked: { tp.deckModel = modelData.id; if (modelData.fps.indexOf(tp.deckFps) < 0) tp.deckFps = modelData.hz } } } }
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Frame rate" }
                                Repeater { model: deckPage.model.fps
                                    Pill { required property var modelData; text: modelData + " a second"; on: tp.deckFps === modelData; onClicked: tp.deckFps = modelData } } }
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "FSR" }
                                Toggle { on: tp.deckFsr; onToggled: function (v) { tp.deckFsr = v }; anchors.verticalCenter: parent.verticalCenter }
                                Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11; width: runCol.width - 180; wrapMode: Text.WordWrap
                                    text: "Drawn at 960×600 and scaled up, as many players choose for battery life." } }
                            Row { spacing: 10
                                Label { width: 110; anchors.verticalCenter: parent.verticalCenter; text: "Real size" }
                                Toggle { on: tp.deckReal; onToggled: function (v) { tp.deckReal = v }; anchors.verticalCenter: parent.verticalCenter }
                                Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11; width: runCol.width - 180; wrapMode: Text.WordWrap
                                    text: "As big as a Deck's screen on this monitor, so text looks as big as it will in the hand." } }
                            Row { spacing: 8
                                Btn { objectName: "deckRunBtn"; primary: true; visible: !deckPage.busy; enabled: !!deckPage.b && deckPage.b.there && !deckPage.t.what; text: "Run as a Steam Deck"
                                    onClicked: tp.tt.deckRun(deckPage.b.id, tp.deckModel, tp.deckFps, tp.deckFsr, tp.deckReal) }
                                Btn { visible: deckPage.busy; danger: true; text: "Stop"; onClicked: tp.tt.stopTest() }
                                Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; secondary: !deckPage.busy
                                    text: deckPage.busy ? "Running as a Deck  " + tp.clock(deckPage.t.seconds || 0) : "It shows how the game looks and reads on a Deck, not how fast it runs on one." } } } }
                    Rectangle { visible: deckPage.busy; width: parent.width; height: dOut.height + 20; radius: 12; color: "#14181E"
                        Column { id: dOut; x: 12; y: 10; width: parent.width - 24; spacing: 2
                            Repeater { model: deckPage.t.lines || []
                                Text { required property var modelData; width: dOut.width; elide: Text.ElideRight; text: modelData; color: "#C9D1DA"; font.family: Theme.t.fontMono; font.pixelSize: 11 } } } }
                    // the last picture of it, with text-size guides drawn to its scale
                    Item { objectName: "deckPicture"; visible: !!deckPage.b && !!deckPage.b.picture.pictureUrl; width: parent.width; height: shot.height + 48
                        readonly property var r: deckPage.b ? deckPage.b.picture : ({})
                        Rectangle { id: shot; width: Math.min(parent.width - 96, 520); height: Math.round(width * 10 / 16); radius: 10; color: "#0B0D10"; clip: true
                            Image { id: shotImg; anchors.fill: parent; source: parent.parent.r.pictureUrl || ""; fillMode: Image.PreserveAspectFit; asynchronous: true; smooth: true } }
                        Column { anchors { left: shot.right; leftMargin: 14; top: shot.top } spacing: 10
                            readonly property real k: shot.width / 1280                 // the picture's pixels per Deck pixel
                            Label { text: "Text guides"; font.pixelSize: 11; font.weight: Font.DemiBold }
                            Repeater { model: [9, 12]
                                Row { required property var modelData; spacing: 6
                                    Rectangle { width: 3; height: Math.max(2, modelData * parent.parent.k); color: modelData === 9 ? Theme.t.danger : tp.good; anchors.verticalCenter: parent.verticalCenter }
                                    Label { text: modelData + " px"; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter } } }
                            Label { width: 70; wrapMode: Text.WordWrap; font.pixelSize: 10; secondary: true; text: "Letters smaller than the red line fail." } }
                        Label { y: shot.height + 8; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                            text: (parent.r.fit && parent.r.fit.words ? parent.r.fit.words + "  " : "") + (parent.r.deckName || "") + ", " + (parent.r.fps || 0) + " a second"
                                  + (parent.r.fsr ? ", FSR" : "") + "  ·  " + (parent.r.whenWords || "") }
                        Btn { anchors { right: parent.right; bottom: parent.bottom } text: "Open the Picture"; onClicked: tp.tt.open(parent.r.picture) } }
                    // Valve's checklist
                    Repeater { model: deckPage.b ? deckPage.b.groups : []
                        Column { id: grp; required property var modelData; width: dc.width; spacing: 6
                            Label { text: grp.modelData.name; font.weight: Font.DemiBold; topPadding: 4 }
                            Repeater { model: grp.modelData.checks
                                Rectangle { id: ck; required property var modelData; objectName: "check_" + modelData.id; width: grp.width; height: ckCol.height + 20; radius: 12; color: Theme.t.hover
                                    readonly property color ink: modelData.value === "yes" ? tp.good : modelData.value === "no" ? Theme.t.danger : Theme.t.text_secondary
                                    Rectangle { x: 14; y: 15; width: 10; height: 10; radius: 5; color: ck.modelData.value ? ck.ink : "transparent"; border.width: 1.5; border.color: ck.ink }
                                    Column { id: ckCol; x: 36; y: 10; width: parent.width - 36 - 160; spacing: 3
                                        Label { width: parent.width; wrapMode: Text.WordWrap; text: ck.modelData.title; font.pixelSize: 13; font.weight: Font.Medium }
                                        Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; text: ck.modelData.hint }
                                        Label { visible: ck.modelData.why !== ""; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 11; color: ck.ink
                                            text: (ck.modelData.mine ? "Worked out: " : "") + ck.modelData.why } }
                                    Row { anchors { right: parent.right; rightMargin: 12; top: parent.top; topMargin: 10 } spacing: 6
                                        Pill { text: "Passes"; on: ck.modelData.mine && ck.modelData.value === "yes"
                                            onClicked: tp.tt.setAnswer(deckPage.b.id, ck.modelData.id, on ? "" : "yes") }
                                        Pill { text: "Doesn't"; on: ck.modelData.mine && ck.modelData.value === "no"
                                            onClicked: tp.tt.setAnswer(deckPage.b.id, ck.modelData.id, on ? "" : "no") } } } } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Valve's Deck Verified criteria, as published for developers. Answers you give win over the worked-out ones; click an answer again to take it back." } } } }
    }
}
