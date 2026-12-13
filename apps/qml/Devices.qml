import QtQuick

// Devices: your gaming mouse, keyboard, dock and headset, set the way you like (huginn_devices.py, huginn_razer.py,
// huginn_corsair.py). The rail lists what's plugged in; the page draws the device in its own lighting and keeps its
// battery, sensitivity, lighting and sleep (a headset: noise cancelling, sidetone, voice prompts, lights and sleep).
// Changes go in at once, and the background service puts them back whenever it reconnects.
GlassWindow {
    id: win
    title: "Devices"; heading: cur.name || ""; glow: "top"; sidebarWidth: 240; padTop: 60; padBottom: 16
    width: 1040; height: 720; minimumWidth: 820; minimumHeight: 560
    readonly property var cur: Backend.current
    readonly property var st: cur.state || ({})
    readonly property var conf: cur.settings || ({})
    readonly property var light: conf.light || ({})
    readonly property var has: cur.has || []
    function hasIt(k) { return has.indexOf(k) >= 0 }
    function glyphOf(kind) { return kind === "keyboard" ? "keyboard" : kind === "dock" ? "battery" : "mouse" }
    function batteryText(s) {
        if (s.asleep) return "Asleep"
        if (s.battery === undefined || s.battery < 0) return ""
        return s.battery + "%" + (s.charging ? ", charging" : "")
    }
    Connections { target: Backend; function onSaid(msg, wrong) { toast.say(msg, wrong) } }
    Timer { interval: 30000; repeat: true; running: win.visible && !Backend.demo; onTriggered: Backend.refresh() }

    sidebar: [
        SideTitle { text: "CONNECTED" },
        Repeater { model: Backend.devices
            SideItem { required property var modelData; objectName: "dev_" + modelData.family; icon: win.glyphOf(modelData.kind); text: modelData.name
                trailing: modelData.state.asleep ? "asleep" : (modelData.state.battery !== undefined && modelData.state.battery >= 0 ? modelData.state.battery + "%" : "")
                selected: Backend.selected === modelData.family; onClicked: Backend.select(modelData.family) } },
        Label { visible: Backend.devices.length === 0; leftPadding: 10; width: parent.width - 10; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
            text: "Razer mice, keyboards and docks, and Corsair headsets, show up here when they're plugged in, or their receiver is." },
        SideTitle { text: "LIGHTING" },
        SideItem { objectName: "gameLighting"; icon: "sparkle"; text: "Game Lighting"; selected: Backend.selected === "lighting"; onClicked: Backend.select("lighting") },
        SideTitle { visible: Backend.headsets.length > 0; text: "HEADSETS" },
        Repeater { model: Backend.headsets
            SideItem { required property var modelData; objectName: "headset_" + modelData.family; icon: "headphones"; text: modelData.name
                trailing: (modelData.state || {}).asleep ? "off" : ((modelData.state || {}).battery !== undefined && modelData.state.battery >= 0 ? modelData.state.battery + "%" : "")
                selected: Backend.selected === "headset"; onClicked: Backend.select("headset") } }
    ]
    toolbar: [ Seg { icon: "refresh"; tip: "Look again"; onClicked: Backend.refresh() } ]
    islands: [ Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 22 } } ]

    // ---------------- nothing plugged in
    Column { visible: Backend.devices.length === 0 && Backend.selected !== "headset" && Backend.selected !== "lighting"; anchors.centerIn: parent; spacing: 10; width: 420
        Glyph { name: "mouse"; size: 64; anchors.horizontalCenter: parent.horizontalCenter; ink: Theme.t.accent }
        Label { text: "No device found"; font.pixelSize: 18; font.weight: Font.DemiBold; anchors.horizontalCenter: parent.horizontalCenter }
        Label { width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
            text: "Plug in the mouse or keyboard, or its wireless receiver. Works now with the Razer Viper Ultimate and its dock, the DeathStalker V2 Pro (full size and TKL), and the Corsair Virtuoso Max Wireless." } }

    // ---------------- a headset
    Flickable { id: hpage; objectName: "headsetPage"; visible: Backend.selected === "headset"; anchors.fill: parent; contentHeight: hcol.height + 30
        boundsBehavior: Flickable.StopAtBounds; clip: true
        readonly property var hs: Backend.headset
        readonly property var v: hs.values || ({})
        readonly property var hst: hs.state || ({})
        Column { id: hcol; x: 20; width: Math.min(hpage.width - 40, 720); spacing: 18

            // the headset, in its lights
            Item { width: parent.width; height: 170
                Rectangle { anchors.fill: parent; radius: 22; color: Theme.t.dark ? "#14171C" : "#1C2027" }
                Glyph { objectName: "headsetLights"; name: "headphones"; size: 96; anchors.centerIn: parent; anchors.verticalCenterOffset: -8
                    ink: !hpage.hs.supported || hpage.v.effect === "own" ? "#AEB6C2" : hpage.v.effect === "none" ? "#3A3F48" : (hpage.v.colour || "#FFFFFF") }
                Label { x: 20; anchors { bottom: parent.bottom; bottomMargin: 14 } text: hpage.hs.supported ? "Wireless receiver" : "Sound and microphone only"; color: "#AEB6C2"; font.pixelSize: 11 }
                Row { visible: !!hpage.hs.supported; anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 14 } spacing: 6
                    Rectangle { width: 26; height: 13; radius: 4; color: "transparent"; border.width: 1.3; border.color: "#E6EAF0"; anchors.verticalCenter: parent.verticalCenter
                        Rectangle { x: 2; y: 2; height: 9; radius: 2; width: Math.max(1, 22 * Math.max(0, hpage.hst.battery || 0) / 100)
                            color: hpage.hst.charging ? "#3DD68C" : (hpage.hst.battery || 0) <= 15 ? "#E5484D" : "#E6EAF0" } }
                    Label { objectName: "headsetBattery"; text: hpage.hst.asleep ? "Off or out of reach" : win.batteryText(hpage.hst); color: "#E6EAF0"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }

            SetCard { visible: !hpage.hs.supported; title: hpage.hs.name || "Headset"
                note: "Its sound and microphone work like any USB headset, and the EQ and 3D sound in Settings › Sound work with it. Its own settings work here with the Virtuoso Max Wireless so far."
                SetRow { glyph: "headphones"; title: "Sound and microphone"; sub: "Working: pick it in Settings › Sound or the Control Centre" }
                SetRow { glyph: "sliders"; title: "EQ and 3D sound"; sub: "In Settings › Sound" } }

            SetCard { visible: !!hpage.hs.supported; title: "Sound"
                note: hpage.hst.asleep ? "The headset is off or out of reach: changes go in when it's back." : hpage.v.anc === "on" ? "With noise cancelling on, the headset turns sidetone off." : ""
                SetRow { title: "Noise cancelling"
                    Row { spacing: 4
                        Repeater { model: [["off", "Off"], ["on", "On"], ["transparency", "Transparency"]]
                            Seg { required property var modelData; objectName: "anc_" + modelData[0]; text: modelData[1]; on: hpage.v.anc === modelData[0]; onClicked: Backend.setAnc(modelData[0]) } } } }
                SetRow { title: "Sidetone"; sub: "How much of your own voice you hear"
                    Row { spacing: 10
                        Meter { objectName: "sidetone"; width: 180; interactive: true; value: (hpage.v.sidetone || 0) / 100; anchors.verticalCenter: parent.verticalCenter
                            onMoved: function (x) { Backend.setSidetone(Math.round(x * 100)) } }
                        Label { width: 40; text: (hpage.v.sidetone || 0) + "%"; secondary: true; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }
                SetRow { title: "Voice prompts"; sub: "The headset says what changed: muted, noise cancelling, battery"
                    Toggle { objectName: "prompts"; on: !!hpage.v.prompts; onToggled: function (x) { Backend.setPrompts(x) } } }
                SetRow { title: "Microphone level and EQ"; sub: "In Settings › Sound, like any headset" } }

            SetCard { visible: !!hpage.hs.supported; title: "Lighting"
                note: hpage.v.effect === "own" ? "The headset runs its own lighting, as it does without software."
                      : "While Sunna has its lights, Sunna also answers its mute button: the headset leaves that to whoever has them."
                SetRow { title: "Colour"
                    Row { spacing: 8
                        Seg { objectName: "hl_own"; text: "Its own"; on: hpage.v.effect === "own"; anchors.verticalCenter: parent.verticalCenter; onClicked: Backend.setHeadsetLight("own", "") }
                        Repeater { model: Backend.palette
                            Rectangle { required property var modelData; width: 22; height: 22; radius: 11; color: modelData; anchors.verticalCenter: parent.verticalCenter
                                readonly property bool picked: hpage.v.effect === "static" && hpage.v.colour === modelData
                                border.width: picked ? 2.5 : 1; border.color: picked ? Theme.t.text : Theme.t.separator
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.setHeadsetLight("static", parent.modelData) } } }
                        Seg { objectName: "hl_none"; text: "Off"; on: hpage.v.effect === "none"; anchors.verticalCenter: parent.verticalCenter; onClicked: Backend.setHeadsetLight("none", "") } } }
                SetRow { title: "Brightness"
                    Row { spacing: 10
                        Meter { objectName: "headsetBrightness"; width: 180; interactive: true; value: (hpage.v.brightness === undefined ? 50 : hpage.v.brightness) / 100; anchors.verticalCenter: parent.verticalCenter
                            onMoved: function (x) { Backend.setHeadsetBrightness(Math.round(x * 100)) } }
                        Label { width: 40; text: (hpage.v.brightness === undefined ? 50 : hpage.v.brightness) + "%"; secondary: true; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } } }

            SetCard { visible: !!hpage.hs.supported; title: "Battery"
                SetRow { title: "Sleep after"; sub: "When nothing's playing"
                    Row { spacing: 4
                        Repeater { model: [[0, "Never"], [5, "5 min"], [10, "10 min"], [30, "30 min"], [60, "1 hr"]]
                            Seg { required property var modelData; objectName: "hsleep" + modelData[0]; text: modelData[1]; on: hpage.v.sleep === modelData[0]; onClicked: Backend.setHeadsetSleep(modelData[0]) } } } } }
        }
    }

    // ---------------- game lighting
    Flickable { id: lpage; objectName: "lightingPage"; visible: Backend.selected === "lighting"; anchors.fill: parent; contentHeight: lcol.height + 30
        boundsBehavior: Flickable.StopAtBounds; clip: true
        readonly property var lt: Backend.lighting
        Column { id: lcol; x: 20; width: Math.min(lpage.width - 40, 720); spacing: 18
            SetCard { title: "On the desktop"
                note: lpage.lt.mode === "sound" ? "The keyboard rises and falls with what's playing; the mouse and dock pulse with it." : lpage.lt.mode === "keys" ? "A calm colour, with the keys a game uses picked out." : "Each device plays the effect you gave it on its own page."
                Item { width: parent.width; height: 52
                    Row { x: 14; anchors.verticalCenter: parent.verticalCenter; spacing: 6
                        Repeater { model: [["device", "Their own effects"], ["keys", "Keys"], ["sound", "Follow the sound"]]
                            Seg { required property var modelData; objectName: "desk_" + modelData[0]; text: modelData[1]; on: lpage.lt.mode === modelData[0]; onClicked: Backend.setLightingMode("", modelData[0]) } } } } }
            SetCard { title: "While you play"
                SetRow { title: "Games' own Razer Chroma lighting"; sub: "Games that light Razer devices on Windows do it here too: Sunna answers at Chroma's own address"
                    Toggle { objectName: "chroma"; on: !!lpage.lt.chroma; onToggled: function (v) { Backend.setChroma(v) } } }
                SetRow { title: "Game events"; sub: "Counter-Strike 2 and Dota 2 tell Sunna your health, flashes, the bomb and mana. Adds a small file to each game's own settings folder."
                    Toggle { objectName: "gsi"; on: !!lpage.lt.gsi; onToggled: function (v) { Backend.setGameEvents(v) } } } }
            SetCard { visible: (lpage.lt.games || []).length > 0; title: "Each game"
                note: "\u201CLike the desktop\u201D follows the choice above. A game's own Chroma lighting, when it has some and that's on, comes first."
                Repeater { model: lpage.lt.games || []
                    SetRow { id: gameRow; required property var modelData; glyph: "gamepad"; title: modelData.name
                        sub: modelData.mode === "keys" ? ({ wasd: "W, A, S and D", shooter: "Movement, abilities and weapons", moba: "Abilities and items", arrows: "Arrows, Space and Enter" })[modelData.keys] : ""
                        Row { spacing: 4
                            Repeater { model: [["", "Like the desktop"], ["keys", "Keys"], ["sound", "Sound"], ["game", "Events"]]
                                Seg { required property var modelData; readonly property var g: gameRow.modelData
                                    visible: modelData[0] !== "game" || g.events; text: modelData[1]; on: g.mode === modelData[0]
                                    onClicked: Backend.setLightingMode(g.id, modelData[0]) } }
                            Seg { visible: gameRow.modelData.mode === "keys"; icon: "keyboard"; tip: "Which keys"
                                onClicked: { var order = ["wasd", "shooter", "moba", "arrows"], g = gameRow.modelData; Backend.setGameKeys(g.id, order[(order.indexOf(g.keys) + 1) % order.length]) } } } } } }
            SetCard { title: "Keys colours"
                SetRow { title: "Background"
                    Row { spacing: 8
                        Repeater { model: ["#16324F", "#1F1235", "#0B2A1F", "#2A1408", "#101010"]
                            Rectangle { required property var modelData; width: 22; height: 22; radius: 11; color: modelData; border.width: lpage.lt.base === modelData ? 2.5 : 1
                                border.color: lpage.lt.base === modelData ? Theme.t.text : Theme.t.separator
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.setKeyColour("base", parent.modelData) } } } } }
                SetRow { title: "The game's keys"
                    Row { spacing: 8
                        Repeater { model: Backend.palette
                            Rectangle { required property var modelData; width: 22; height: 22; radius: 11; color: modelData; border.width: lpage.lt.pick === modelData ? 2.5 : 1
                                border.color: lpage.lt.pick === modelData ? Theme.t.text : Theme.t.separator
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.setKeyColour("pick", parent.modelData) } } } } } }
        }
    }

    // ---------------- the device
    Flickable { id: page; visible: Backend.devices.length > 0 && Backend.selected !== "headset" && Backend.selected !== "lighting"; anchors.fill: parent; contentHeight: col.height + 30
        boundsBehavior: Flickable.StopAtBounds; clip: true
        Column { id: col; x: 20; width: Math.min(page.width - 40, 720); spacing: 18

            // the device, drawn in its own lighting
            Item { width: parent.width; height: 210
                Rectangle { anchors.fill: parent; radius: 22; color: Theme.t.dark ? "#14171C" : "#1C2027" }
                Preview { id: preview; anchors.centerIn: parent; anchors.verticalCenterOffset: -8; kind: win.cur.kind || "mouse"; rows: (win.cur.keys || [6, 22])[0]; cols: (win.cur.keys || [6, 22])[1]
                    effect: win.light.effect || "none"; colours: win.light.colours || []; speed: win.light.speed || 2; level: (win.light.brightness === undefined ? 80 : win.light.brightness) / 100 }
                Column { x: 20; anchors { bottom: parent.bottom; bottomMargin: 14 } spacing: 2
                    Label { text: (win.cur.wireless ? "Wireless receiver" : "Cable") + (win.st.firmware ? "  ·  firmware " + win.st.firmware : ""); color: "#AEB6C2"; font.pixelSize: 11 } }
                Row { visible: win.hasIt("battery"); anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 14 } spacing: 6
                    Rectangle { width: 26; height: 13; radius: 4; color: "transparent"; border.width: 1.3; border.color: "#E6EAF0"; anchors.verticalCenter: parent.verticalCenter
                        Rectangle { x: 2; y: 2; height: 9; radius: 2; width: Math.max(1, 22 * Math.max(0, win.st.battery || 0) / 100)
                            color: win.st.charging ? "#3DD68C" : (win.st.battery || 0) <= 15 ? "#E5484D" : "#E6EAF0" } }
                    Label { objectName: "battery"; text: win.batteryText(win.st); color: "#E6EAF0"; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }

            // lighting
            SetCard { title: "Lighting"
                note: win.light.effect === "reactive" ? "Keys light as you press them, then fade." : win.light.effect === "starlight" ? "Lights twinkle on and off at random." : ""
                Item { width: parent.width; height: fx.height + 20
                    Flow { id: fx; x: 14; y: 10; width: parent.width - 28; spacing: 6
                        Repeater { model: [["none", "Off"], ["static", "Steady"], ["breath", "Breathing"], ["spectrum", "Colour cycle"], ["wave", "Wave"], ["reactive", "Reactive"], ["starlight", "Starlight"]]
                            Seg { required property var modelData; visible: (win.cur.effects || []).indexOf(modelData[0]) >= 0; objectName: "fx_" + modelData[0]
                                text: modelData[1]; on: win.light.effect === modelData[0]; onClicked: Backend.setEffect(modelData[0]) } } } }
                SetRow { visible: ["static", "breath", "reactive", "starlight"].indexOf(win.light.effect) >= 0; title: "Colour"
                    sub: win.light.effect === "breath" || win.light.effect === "starlight" ? "One colour, two, or random (none)" : ""
                    Row { spacing: 8
                        Repeater { model: Backend.palette
                            Rectangle { required property var modelData; width: 22; height: 22; radius: 11; color: modelData; anchors.verticalCenter: parent.verticalCenter
                                border.width: (win.light.colours || [])[0] === modelData ? 2.5 : 1; border.color: (win.light.colours || [])[0] === modelData ? Theme.t.text : Theme.t.separator
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { if (!(win.light.colours || []).length) Backend.setColours(1); Backend.setColour(0, parent.modelData) } } } }
                        Seg { visible: win.light.effect === "breath" || win.light.effect === "starlight"; text: (win.light.colours || []).length === 2 ? "Two" : (win.light.colours || []).length === 1 ? "One" : "Random"
                            onClicked: Backend.setColours(((win.light.colours || []).length + 1) % 3) } } }
                SetRow { visible: win.light.effect === "reactive" || win.light.effect === "starlight"; title: "Speed"
                    Row { spacing: 4
                        Repeater { model: [[1, "Quick"], [2, "Medium"], [3, "Slow"]]
                            Seg { required property var modelData; text: modelData[1]; on: (win.light.speed || 2) === modelData[0]; onClicked: Backend.setSpeed(modelData[0]) } } } }
                SetRow { visible: win.hasIt("brightness"); title: "Brightness"
                    Row { spacing: 10
                        Meter { objectName: "brightness"; width: 180; interactive: true; value: (win.light.brightness === undefined ? 80 : win.light.brightness) / 100; anchors.verticalCenter: parent.verticalCenter
                            onMoved: function (v) { Backend.setBrightness(Math.round(v * 100)) } }
                        Label { width: 40; text: (win.light.brightness === undefined ? 80 : win.light.brightness) + "%"; secondary: true; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }
                SetRow { visible: Backend.devices.length > 1; title: "Same lighting on every device"; sub: "Change it on one, and the others follow"
                    Toggle { objectName: "sync"; on: Backend.sync; onToggled: function (v) { Backend.setSync(v) } } } }

            // sensitivity
            SetCard { visible: win.hasIt("dpi"); title: "Sensitivity"
                note: "The mouse's DPI button steps through these. Pick one to make it the one in use, and move the slider to change it."
                Item { width: parent.width; height: 70
                    Row { x: 14; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                        Repeater { model: win.conf.stages || []
                            Pressable { required property var modelData; required property int index; objectName: "stage" + index
                                readonly property bool on: (win.conf.active || 1) === index + 1
                                width: 86; height: 48; radius: 12; color: on ? Theme.t.accent : (hovered ? Theme.t.hover : Theme.t.menu_bg)
                                border.width: 1; border.color: on ? Theme.t.accent : Theme.t.menu_border
                                onClicked: Backend.setActive(index + 1)
                                Column { anchors.centerIn: parent
                                    Label { anchors.horizontalCenter: parent.horizontalCenter; text: modelData[0]; font.pixelSize: 15; font.weight: Font.DemiBold; color: parent.parent.on ? Theme.t.onAccent : Theme.t.text }
                                    Label { anchors.horizontalCenter: parent.horizontalCenter; text: "DPI"; font.pixelSize: 9; color: parent.parent.on ? Theme.t.onAccent : Theme.t.text_secondary } } } }
                        Seg { visible: (win.conf.stages || []).length < 5; icon: "plus"; tip: "Add a stage"; anchors.verticalCenter: parent.verticalCenter; onClicked: Backend.addStage() }
                        Seg { visible: (win.conf.stages || []).length > 1; icon: "minus"; tip: "Remove the one in use"; anchors.verticalCenter: parent.verticalCenter; onClicked: Backend.removeStage((win.conf.active || 1) - 1) } } }
                SetRow { title: "DPI of the one in use"; sub: "100 to " + (win.cur.dpiMax || 20000)
                    Row { spacing: 10
                        Meter { id: dpiMeter; objectName: "dpi"; width: 220; interactive: true; anchors.verticalCenter: parent.verticalCenter
                            readonly property int cur: ((win.conf.stages || [])[(win.conf.active || 1) - 1] || [800])[0]
                            value: Math.sqrt((cur - 100) / ((win.cur.dpiMax || 20000) - 100))          // (more room for the usual sizes)
                            onMoved: function (v) { Backend.setStage((win.conf.active || 1) - 1, 100 + v * v * ((win.cur.dpiMax || 20000) - 100)) } }
                        Label { width: 60; text: dpiMeter.cur; secondary: true; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter } } }
                SetRow { title: "Polling rate"; sub: "How often it reports: higher is smoother, lower saves battery"
                    Row { spacing: 4
                        Repeater { model: [125, 500, 1000]
                            Seg { required property int modelData; objectName: "poll" + modelData; text: modelData + " Hz"; on: (win.conf.polling || 1000) === modelData; onClicked: Backend.setPolling(modelData) } } } } }

            // power
            SetCard { visible: win.hasIt("idle"); title: "Battery"
                SetRow { title: "Sleep after"; sub: "Without being moved"
                    Row { spacing: 4
                        Repeater { model: [[60, "1 min"], [120, "2 min"], [300, "5 min"], [600, "10 min"], [900, "15 min"]]
                            Seg { required property var modelData; text: modelData[1]; on: (win.conf.idle || 300) === modelData[0]; onClicked: Backend.setIdle(modelData[0]) } } } }
                SetRow { title: "Warn me at"; sub: "A notice, and its battery shows in the top bar"
                    Row { spacing: 4
                        Repeater { model: [5, 10, 15, 20, 25]
                            Seg { required property int modelData; text: modelData + "%"; on: (win.conf.low || 15) === modelData; onClicked: Backend.setLow(modelData) } } } } }
        }
    }

    // ------------------------------------------------------------ the drawn device, lit as it is
    component Preview: Item {
        id: pv
        property string kind: "mouse"
        property int rows: 6
        property int cols: 22
        property string effect: "none"
        property var colours: []
        property int speed: 2
        property real level: 0.8
        property real t: 0
        width: kind === "keyboard" ? cols * 22 + 24 : kind === "dock" ? 150 : 96
        height: kind === "keyboard" ? rows * 22 + 24 : kind === "dock" ? 70 : 150
        NumberAnimation on t { from: 0; to: 1000; duration: 1000000; loops: Animation.Infinite; running: pv.visible }
        function base(i) { return colours.length ? colours[Math.min(i, colours.length - 1)] : "#3DD68C" }
        function lit(c, r) {                                   // the colour of light (column c, row r) now
            var s = t * (0.6 + 0.2 * (3 - speed))
            if (effect === "none") return Qt.rgba(0.12, 0.13, 0.15, 1)
            if (effect === "static" || effect === "reactive") return effect === "reactive" ? Qt.darker(base(0), 2.6) : base(0)
            if (effect === "spectrum") return Qt.hsva((s * 0.08) % 1, 0.85, 1, 1)
            if (effect === "wave") return Qt.hsva(((s * 0.12) + c / Math.max(1, cols)) % 1, 0.85, 1, 1)
            if (effect === "breath") {
                var a = 0.5 + 0.5 * Math.sin(s * 1.6), two = colours.length === 2
                var k = colours.length === 0 ? Qt.hsva((Math.floor(s * 1.6 / 6.283) * 0.37) % 1, 0.8, 1, 1) : base(two && Math.sin(s * 0.8) < 0 ? 1 : 0)
                return Qt.rgba(k.r * a, k.g * a, k.b * a, 1)
            }
            if (effect === "starlight") {
                var on = Math.sin(c * 12.9898 + r * 78.233 + Math.floor(s * 2) * 3.1) > 0.85
                var b = colours.length ? base((c + r) % colours.length) : Qt.hsva(((c * 7 + r * 3) % 10) / 10, 0.8, 1, 1)
                return on ? b : Qt.rgba(0.1, 0.11, 0.13, 1)
            }
            return base(0)
        }
        function dim(k) { return Qt.rgba(k.r * (0.25 + 0.75 * level), k.g * (0.25 + 0.75 * level), k.b * (0.25 + 0.75 * level), 1) }
        // a keyboard: its keys as the grid the lighting uses
        Rectangle { visible: pv.kind === "keyboard"; anchors.fill: parent; radius: 14; color: "#0B0D10"; border.width: 1; border.color: "#2A2F38"
            Grid { x: 12; y: 12; rows: pv.rows; columns: pv.cols; spacing: 2
                Repeater { model: pv.kind === "keyboard" ? pv.rows * pv.cols : 0
                    Rectangle { required property int index; width: 20; height: 20; radius: 4; color: "#15181D"
                        Rectangle { anchors.fill: parent; anchors.margins: 1.5; radius: 3; color: pv.dim(pv.lit(index % pv.cols, Math.floor(index / pv.cols))); opacity: 0.85 } } } } }
        // a mouse: its logo lit
        Item { visible: pv.kind === "mouse"; anchors.fill: parent
            Rectangle { anchors.fill: parent; radius: 46; color: "#0B0D10"; border.width: 1; border.color: "#2A2F38" }
            Rectangle { x: parent.width / 2 - 1; y: 6; width: 2; height: 52; color: "#2A2F38" }
            Rectangle { x: parent.width / 2 - 5; y: 22; width: 10; height: 20; radius: 5; color: "#1A1E24" }
            Rectangle { id: logo; width: 26; height: 26; radius: 13; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 30 }
                color: pv.dim(pv.lit(0, 0))
                Rectangle { anchors.centerIn: parent; width: 44; height: 44; radius: 22; color: logo.color; opacity: 0.18; z: -1 } } }
        // a dock: its ring lit
        Item { visible: pv.kind === "dock"; anchors.fill: parent
            Rectangle { anchors.fill: parent; radius: 35; color: "#0B0D10"; border.width: 1; border.color: "#2A2F38" }
            Rectangle { anchors { fill: parent; margins: 8 } radius: 27; color: "transparent"; border.width: 4; border.color: pv.dim(pv.lit(0, 0)) } }
    }
}
