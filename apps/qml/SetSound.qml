import QtQuick

// Sound: where sound goes and comes from, how loud, and each app playing right now.
Column {
    id: pg
    width: parent ? parent.width : 600; spacing: 18
    readonly property var s: Backend.sound
    readonly property var out: (s.outputs || []).filter(function (e) { return e.default })[0] || null
    readonly property var mic: (s.inputs || []).filter(function (e) { return e.default })[0] || null
    readonly property var sp: s.speakers || ({})
    readonly property var sa: s.spatial || ({})
    // where each speaker stands in the room drawing, as fractions of it (the listener in the middle)
    readonly property var spots: ({ FL: [0.24, 0.17], FC: [0.5, 0.12], FR: [0.76, 0.17], FLC: [0.37, 0.14], FRC: [0.63, 0.14], LFE: [0.9, 0.17],
                                    SL: [0.07, 0.5], SR: [0.93, 0.5], RL: [0.2, 0.86], RC: [0.5, 0.88], RR: [0.8, 0.86], MONO: [0.5, 0.12],
                                    TFL: [0.34, 0.3], TFC: [0.5, 0.26], TFR: [0.66, 0.3], TC: [0.5, 0.5], TRL: [0.34, 0.7], TRC: [0.5, 0.74], TRR: [0.66, 0.7] })
    SetCard { visible: pg.s.available === false
        SetRow { title: "Sound can't be changed here"; sub: "pactl isn't installed (it comes with pulseaudio-utils), so PipeWire can't be reached."; glyph: "volume" } }
    SetCard { visible: pg.out !== null; title: "Output"
        SetRow { title: "Play sound through"; sub: pg.out ? pg.out.port : ""
            SetPick { text: pg.out ? pg.out.label : ""; onClicked: win.pick("Play sound through", pg.s.outputs.map(function (e) { return { id: e.name, label: e.label, sub: e.port } }), pg.out.name,
                                                                         function (v) { Backend.setDefaultDevice("outputs", v) }) } }
        SetRow { title: "Volume"
            Row { spacing: 10
                Seg { icon: pg.out && pg.out.mute ? "x" : "volume"; tip: pg.out && pg.out.mute ? "Unmute" : "Mute"; onClicked: Backend.setMute("outputs", pg.out.name, !pg.out.mute) }
                SetSlider { width: 260; anchors.verticalCenter: parent.verticalCenter; value: pg.out ? pg.out.volume / 100 : 0; highText: pg.out ? Math.round(live * 100) + "%" : ""
                    onMoved: function (v) { Backend.setVolume("outputs", pg.out.name, Math.round(v * 100)) } }
                Seg { icon: "play"; tip: "Play a test sound"; onClicked: Backend.testSound() } } } }
    SetCard { objectName: "speakers"; visible: pg.out !== null && !!pg.sp.sink && ((pg.sp.layouts || []).length > 1 || (pg.sp.channels || []).length > 2 || !!pg.sp.passthrough)
        title: "Speakers"; note: "Click a speaker: it says where it should be. If one speaks from the wrong place, swap its cable."
        SetRow { visible: (pg.sp.layouts || []).length > 1; title: "Layout"; sub: "How many speakers are connected"
            SetPick { objectName: "layoutPick"; text: pg.sp.layout || "Stereo"
                onClicked: win.pick("Speaker layout", (pg.sp.layouts || []).map(function (l) { return { id: l.id, label: l.label, sub: l.speakers + " channels" } }),
                                    ((pg.sp.layouts || []).filter(function (l) { return l.label === pg.sp.layout })[0] || {}).id || "",
                                    function (v) { Backend.setSpeakerLayout(v) }) } }
        Item { objectName: "room"; width: parent.width; height: 196
            Rectangle { id: room; anchors.horizontalCenter: parent.horizontalCenter; y: 8; width: Math.min(parent.width - 32, 420); height: 180; radius: 14
                color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.12)
                Glyph { anchors.centerIn: parent; name: "user"; size: 26; ink: "#8A93A6" }
                Repeater { model: pg.sp.channels || []
                    Rectangle { required property var modelData; readonly property var at: pg.spots[modelData.pos] || [0.5, 0.5]
                        width: Math.max(44, tag.implicitWidth + 16); height: 26; radius: 13; x: at[0] * room.width - width / 2; y: at[1] * room.height - height / 2
                        color: hit.pressed ? "#3B6CF0" : hit.containsMouse ? Qt.rgba(0.23, 0.42, 0.94, 0.45) : Qt.rgba(0.23, 0.42, 0.94, 0.22)
                        border.width: 1; border.color: Qt.rgba(0.36, 0.55, 1, 0.6)
                        Label { id: tag; anchors.centerIn: parent; text: modelData.pos === "LFE" ? "Sub" : modelData.pos; font.pixelSize: 12; font.weight: Font.DemiBold }
                        MouseArea { id: hit; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: Backend.testSpeaker(modelData.pos) } } }
                Label { anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 30; font.pixelSize: 11; color: "#8A93A6"
                    text: (pg.sp.channels || []).length > 2 ? (pg.sp.channels || []).length + " channels" : "" } } }
        SetRow { visible: (pg.sp.channels || []).length > 2; title: "Fill every speaker with stereo"
            sub: "Music and other stereo sound plays from all of them, voices from the centre. Off: stereo stays in the front two."
            Toggle { objectName: "upmix"; on: !!pg.s.upmix; onToggled: function (v) { Backend.setUpmix(v) } } }
        SetRow { visible: !!pg.sp.passthrough; title: "Send to my receiver untouched"
            sub: "Over HDMI or optical, for a receiver or soundbar that decodes these itself. Only apps that send them use it." }
        Repeater { model: pg.sp.passthrough || []
            SetRow { required property var modelData; title: modelData.label
                Toggle { on: !!modelData.on
                    onToggled: function (v) { Backend.setPassthrough((pg.sp.passthrough || []).filter(function (p) { return p.id === modelData.id ? v : p.on }).map(function (p) { return p.id })) } } } } }
    SetCard { objectName: "spatial"; visible: !!pg.sa.available; title: "3D sound for headphones"
        note: "Sound comes from around you instead of inside your head: 7.1.4 films and games from where each speaker would stand, and stereo from two speakers in front (spread around you while stereo fill is on). Measured on a Neumann KU100 dummy head by the University of York's SADIE project."
        SetRow { title: "3D sound"; glyph: "headphones"; tile: "#7C4DFF"
            sub: !pg.sa.on ? "Off" : pg.sa.active ? "On · hearing it now through " + (pg.sa.output || "your headphones") : "On · it comes in when headphones are in use"
            Toggle { objectName: "spatialToggle"; on: !!pg.sa.on; onToggled: function (v) { Backend.setSpatial(v) } } } }
    SetCard { visible: pg.mic !== null; title: "Input"
        SetRow { title: "Listen through"; sub: pg.mic ? pg.mic.port : ""
            SetPick { text: pg.mic ? pg.mic.label : ""; onClicked: win.pick("Listen through", pg.s.inputs.map(function (e) { return { id: e.name, label: e.label, sub: e.port } }), pg.mic.name,
                                                                         function (v) { Backend.setDefaultDevice("inputs", v) }) } }
        SetRow { title: "Input level"
            Row { spacing: 10
                Seg { icon: pg.mic && pg.mic.mute ? "x" : "mic"; tip: pg.mic && pg.mic.mute ? "Unmute" : "Mute"; onClicked: Backend.setMute("inputs", pg.mic.name, !pg.mic.mute) }
                SetSlider { width: 260; anchors.verticalCenter: parent.verticalCenter; value: pg.mic ? pg.mic.volume / 100 : 0; highText: pg.mic ? Math.round(live * 100) + "%" : ""
                    onMoved: function (v) { Backend.setVolume("inputs", pg.mic.name, Math.round(v * 100)) } } } } }
    SetCard { id: alerts; title: "Alerts"; note: "The alert sound is what an app's bell plays (a terminal's beep, a question that needs an answer). Accessibility can flash the screen instead."
        readonly property var fx: pg.s.effects || ({})
        readonly property var names: { var o = {}; (pg.s.alerts || []).forEach(function (a) { o[a.id] = a.label }); return o }
        SetRow { title: "Alert sound"; glyph: "bell"; tile: "#C2185B"
            Row { spacing: 8
                SetPick { objectName: "alertPick"; text: alerts.names[alerts.fx.alert || "bell"] || "Bell"
                    onClicked: win.pick("Alert sound", (pg.s.alerts || []).map(function (a) { return { id: a.id, label: a.label } }), (pg.s.effects || {}).alert || "bell",
                                        function (v) { Backend.setSoundEffect("alert", v) }) }
                Seg { icon: "play"; tip: "Play it"; onClicked: Backend.tryAlert((pg.s.effects || {}).alert || "bell") } } }
        SetRow { title: "Alert volume"
            SetSlider { width: 240; glyphLeft: "volume"; value: (pg.s.effects || {}).alertVolume !== undefined ? pg.s.effects.alertVolume : 0.7
                onMoved: function (v) { Backend.setSoundEffect("alertVolume", Math.round(v * 100) / 100) } } }
        SetRow { title: "A click when the volume keys change it"; sub: "So you hear how loud it is"
            Toggle { on: (pg.s.effects || {}).volumeFeedback !== false; onToggled: function (v) { Backend.setSoundEffect("volumeFeedback", v) } } }
        SetRow { title: "Notification sounds"; sub: "Which apps make a sound is in Notifications"; chevron: true; onClicked: win.go("notifications") } }
    SetCard { visible: pg.s.available !== false; title: "Apps playing now"; note: (pg.s.apps || []).length ? "Each app's own volume, on top of the main one." : "Nothing is playing sound right now."
        Repeater { model: pg.s.apps || []
            SetRow { required property var modelData; title: modelData.app; sub: modelData.what; glyph: "music"; tile: "#C2185B"
                Row { spacing: 10
                    Seg { icon: modelData.mute ? "x" : "volume"; onClicked: Backend.setAppMute(modelData.index, !modelData.mute) }
                    SetSlider { width: 200; anchors.verticalCenter: parent.verticalCenter; value: modelData.volume / 100; onMoved: function (v) { Backend.setAppVolume(modelData.index, Math.round(v * 100)) } } } } } }
}
