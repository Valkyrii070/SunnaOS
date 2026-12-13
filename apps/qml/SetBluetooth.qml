import QtQuick

// Bluetooth: on or off, the devices you've paired, ones nearby to pair, and the codecs headphones get (Ubuntu's,
// and LHDC built here when asked: Huginn ships none of it, huginn-lhdc downloads Google's and builds it).
Column {
    id: pg
    width: parent ? parent.width : 600; spacing: 18
    readonly property var b: Backend.bluetooth
    readonly property var lh: pg.b.lhdc || ({ state: "unavailable" })
    readonly property bool lhBusy: pg.lh.state === "building" || pg.lh.state === "removing"
    Timer { interval: 3000; repeat: true; running: pg.lhBusy && pg.visible; onTriggered: Backend.refreshLhdc() }
    readonly property bool scanning: Backend.busy.indexOf("bluetooth") >= 0
    readonly property var kinds: ({ headphones: "headphones", speaker: "speaker", keyboard: "keyboard", mouse: "mouse", gamepad: "gamepad", phone: "phone", computer: "desktop", pen: "edit", device: "bluetooth" })
    SetCard { visible: pg.b.available === false || pg.b.present === false
        SetRow { title: pg.b.available === false ? "Bluetooth isn't available here" : "No Bluetooth on this computer"; glyph: "bluetooth"
            sub: pg.b.available === false ? "BlueZ isn't installed or isn't running." : "Plug in a Bluetooth adapter and it shows up here." } }
    SetCard { visible: pg.b.available !== false && pg.b.present !== false
        SetRow { title: "Bluetooth"; glyph: "bluetooth"; tile: "#3B6CF0"
            sub: pg.b.powered ? "On · this computer shows as “" + (pg.b.name || "") + "”" : "Off"
            Toggle { on: !!pg.b.powered; onToggled: function (v) { Backend.setBluetooth(v) } } }
        SetRow { visible: !!pg.b.powered; title: "Visible to others"; sub: "Lets a phone or another computer find this one to pair"
            Toggle { on: !!pg.b.discoverable; onToggled: function (v) { Backend.setDiscoverable(v) } } } }
    SetCard { visible: !!pg.b.powered && (pg.b.devices || []).some(function (d) { return d.paired }); title: "My devices"
        Repeater { model: (pg.b.devices || []).filter(function (d) { return d.paired })
            SetRow { required property var modelData; title: modelData.name; glyph: pg.kinds[modelData.kind] || "bluetooth"; tile: modelData.connected ? "#3B6CF0" : "#7D8CA3"
                sub: (modelData.connected ? "Connected" : "Not connected") + (modelData.battery >= 0 ? " · battery " + modelData.battery + "%" : "")
                Row { spacing: 8
                    Btn { text: modelData.connected ? "Disconnect" : "Connect"; onClicked: Backend.setConnected(modelData.mac, !modelData.connected) }
                    Seg { icon: "trash"; tip: "Forget"; onClicked: { var m = modelData.mac, nm = modelData.name; win.confirm("Forget “" + nm + "”?", "To use it again you'll pair it again.", "Forget", function () { Backend.unpair(m) }) } } } } } }
    SetCard { visible: !!pg.b.powered; title: "Nearby"
        note: pg.scanning ? "Looking… put the device in pairing mode (usually by holding its button)." : "Put the device in pairing mode, then look."
        Repeater { model: (pg.b.devices || []).filter(function (d) { return !d.paired })
            SetRow { required property var modelData; title: modelData.name; glyph: pg.kinds[modelData.kind] || "bluetooth"; sub: modelData.mac
                Btn { text: "Pair"; primary: true; onClicked: Backend.pair(modelData.mac) } } }
        SetRow { title: pg.scanning ? "Looking for devices…" : "Look for devices"; chevron: !pg.scanning; onClicked: Backend.scanBluetooth() } }
    // a phone: paired over Wi-Fi by an app with a name of its own, said plainly
    SetCard { title: "Your phone"
        SetRow { objectName: "openPhone"; title: "Link your phone"; glyph: "phone"; tile: "#5EEAD4"; chevron: true
            sub: "Bifrost (Phone) brings your phone's texts, calls, files and notifications to this computer, over Wi‑Fi."
            onClicked: Backend.openApp("phone") } }
    SetCard { visible: pg.b.available !== false && pg.b.present !== false; title: "Sound for headphones"
        note: "Headphones get the best codec both sides have."
        SetRow { title: "Built in"; glyph: "headphones"; tile: "#7D8CA3"; sub: "SBC, LDAC, aptX, aptX HD, LC3 and Opus" }
        SetRow { objectName: "lhdc"; visible: pg.lh.state !== "unavailable"; title: "LHDC"; glyph: pg.lhBusy ? "refresh" : "headphones"
            tile: pg.lh.state === "ready" ? "#3B6CF0" : pg.lh.state === "failed" ? "#E8A10C" : "#7D8CA3"
            sub: pg.lhBusy ? (pg.lh.step || "Starting") + "…"
                : pg.lh.state === "ready" ? "Built on this computer from " + (pg.lh.source || "Google's Android source")
                    + (pg.lh.needsRestart ? ". Restart sound to start using it." : pg.lh.outdated ? ". A Sunna update has a newer Bluetooth plugin: build it again." : ".")
                : pg.lh.state === "failed" ? "It didn't build: " + (pg.lh.error || "no reason given")
                : pg.lh.state === "waiting" ? "Waiting for the internet: " + (pg.lh.error || "it couldn't download")
                : "For headphones that have it. Sunna doesn't include it: this computer downloads it from Google's Android source and builds it, in a few minutes."
            Row { spacing: 8
                Btn { visible: pg.lh.state === "ready" && !!pg.lh.needsRestart; text: "Restart sound"; primary: true; onClicked: Backend.restartSound() }
                Btn { visible: !pg.lhBusy && !!pg.lh.canChange && (pg.lh.state !== "ready" || !!pg.lh.outdated)
                    text: pg.lh.state === "none" ? "Build LHDC" : pg.lh.state === "ready" ? "Build again" : "Try again"; primary: pg.lh.state === "none"
                    onClicked: Backend.addLhdc() }
                Btn { visible: pg.lh.state === "ready" && !!pg.lh.canChange; text: "Remove"
                    onClicked: win.confirm("Take LHDC out?", "Ubuntu's Bluetooth plugin comes back, with LDAC and aptX. You can build LHDC again any time.", "Remove",
                                           function () { Backend.removeLhdc() }) } } } }
}
