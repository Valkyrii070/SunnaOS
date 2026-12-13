import QtQuick

// Phone, "in your hand": no lists. The phone you picked stands in the middle of the window, filled as far as its
// battery is; what you can do to it sits around it in a ring of round buttons.
GlassWindow {
    id: win
    title: "Bifrost"; width: 820; height: 640; glow: "centre"
    readonly property color pick: Qt.rgba(tintColor.r, tintColor.g, tintColor.b, 0.18)
    readonly property var dev: Backend.device
    readonly property bool live: !!dev.id && dev.paired && dev.here
    property bool choosing: false
    property var chosen: []
    Connections { target: Backend; function onSaid(msg, wrong) { toast.say(msg, wrong) } }

    islands: [
        Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 18 } },
        Item { anchors.fill: parent; z: 20; visible: win.choosing
            Rectangle { anchors.fill: parent; radius: win.r; color: Qt.alpha(Theme.t.text, 0.4); MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onClicked: win.choosing = false } }
            Rectangle { anchors.centerIn: parent; width: Math.min(460, parent.width - 32); height: 130 + Math.max(1, Backend.choices.length) * 36; radius: Theme.t.radiusCard; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
                MouseArea { anchors.fill: parent }
                Label { x: 22; y: 20; font.pixelSize: 16; font.weight: Font.DemiBold; text: "Send to " + (win.dev.name || "") }
                Column { x: 16; y: 52; width: parent.width - 32
                    Label { visible: Backend.choices.length === 0; x: 6; height: 36; verticalAlignment: Text.AlignVCenter; secondary: true; text: "Nothing recent. Use “Send to Phone” on a file in Files." }
                    Repeater { model: win.choosing ? Backend.choices : []
                        Pressable { required property var modelData; readonly property bool on: win.chosen.indexOf(modelData.path) >= 0; width: parent.width; height: 36; radius: Theme.t.radiusControl; Accessible.name: modelData.name; color: on ? win.pick : hovered ? Theme.t.hover : "transparent"
                            onClicked: { var c = win.chosen.slice(), i = c.indexOf(modelData.path); if (i >= 0) c.splice(i, 1); else c.push(modelData.path); win.chosen = c }
                            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: parent.on ? "check" : "file"; size: 14; ink: parent.on ? Theme.t.accent : Theme.t.text_secondary }
                            Label { x: 34; width: parent.width - 170; elide: Text.ElideMiddle; anchors.verticalCenter: parent.verticalCenter; text: modelData.name }
                            Label { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } text: modelData.where + " · " + modelData.size; secondary: true; font.pixelSize: 11 } } } }
                Row { anchors { right: parent.right; rightMargin: 22; bottom: parent.bottom; bottomMargin: 18 } spacing: 8
                    Btn { text: "Cancel"; Accessible.name: text; onClicked: win.choosing = false }
                    Btn { primary: true; Accessible.name: text; opacity: win.chosen.length ? 1 : 0.5; text: win.chosen.length > 1 ? "Send " + win.chosen.length + " Files" : "Send"; onClicked: { if (win.chosen.length) { Backend.sendFiles(win.chosen); win.choosing = false } } } } } }
    ]

    // ---------------- nothing to talk to
    Column {
        visible: !Backend.ready || Backend.devices.length === 0
        anchors.centerIn: parent; spacing: 14; width: Math.min(400, parent.width - 40)
        Glyph { name: "phone"; size: 54; ink: Theme.t.accent; anchors.horizontalCenter: parent.horizontalCenter }
        Label { width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 20; font.weight: Font.DemiBold
            text: Backend.ready ? "Looking for your phone…" : "The phone service is unavailable" }
        Column { visible: Backend.ready; width: parent.width; spacing: 8
            Repeater { model: ["Install KDE Connect on your phone and open it.",
                               "Join the same Wi-Fi as this computer.",
                               "Allow it to find devices on your network if your phone asks."]
                Label { required property string modelData; required property int index; width: parent.width; wrapMode: Text.Wrap
                    text: (index + 1) + ". " + modelData } } }
        Label { visible: !Backend.ready; width: parent.width; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
            text: "Check Software Update for a Sunna OS update." }
        Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: 8
            Btn { objectName: "lookAgain"; visible: Backend.ready; primary: true; text: "Look again"; Accessible.name: text; onClicked: Backend.refresh() }
            Btn { text: "Bifrost Help"; Accessible.name: text; onClicked: Qt.openUrlExternally(Qt.resolvedUrl("../help/phone.md")) } } }

    // ---------------- the phone, and what you can do to it
    component Orb: Item { id: orb; property string icon: ""; property string label: ""; property string hint: ""; signal clicked(); width: 150; height: 96
        Pressable { id: ball; anchors.horizontalCenter: parent.horizontalCenter; width: 58; height: 58; radius: Math.min(width / 2, Theme.t.radiusPill); Accessible.name: orb.label; Accessible.description: orb.hint; color: hovered ? Theme.t.accent : win.pick; border.width: 1; border.color: Theme.t.accent; onClicked: orb.clicked()
            Glyph { anchors.centerIn: parent; name: orb.icon; size: 22; ink: ball.hovered ? Theme.t.onAccent : Theme.t.accent } }
        Label { y: 64; anchors.horizontalCenter: parent.horizontalCenter; text: orb.label; font.weight: Font.DemiBold; font.pixelSize: 13 }
        Label { y: 81; width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; text: orb.hint; secondary: true; font.pixelSize: 10 } }

    Flickable {
        id: phoneScroll
        enabled: !win.choosing
        visible: Backend.ready && Backend.devices.length > 0 && !!win.dev.id
        anchors { fill: parent; topMargin: 58; bottomMargin: 12; leftMargin: 16; rightMargin: 16 }
        clip: true; contentWidth: width; contentHeight: stage.height; boundsBehavior: Flickable.StopAtBounds
        Connections {
            target: win
            function onActiveFocusItemChanged() {
                var item = win.activeFocusItem
                var ancestor = item
                while (ancestor && ancestor !== stage) ancestor = ancestor.parent
                if (!ancestor) return
                var top = item.mapToItem(stage, 0, 0).y
                if (top < phoneScroll.contentY + 4)
                    phoneScroll.contentY = Math.max(0, top - 4)
                else if (top + item.height + 4 > phoneScroll.contentY + phoneScroll.height)
                    phoneScroll.contentY = Math.min(phoneScroll.contentHeight - phoneScroll.height, top + item.height + 4 - phoneScroll.height)
            }
        }
        Item { id: stage; width: parent.width; height: details.y + details.height + 12
            Flow { id: actions; width: parent.width; spacing: 8
                Repeater { model: Backend.devices
                    Seg { required property var modelData; text: modelData.name; Accessible.name: text; on: Backend.picked === modelData.id
                        tip: !modelData.paired ? "Not paired" : modelData.here ? "Connected" : "Out of reach"
                        onClicked: Backend.pick(modelData.id) } }
                Seg { icon: "history"; text: "Look again"; Accessible.name: text; onClicked: Backend.refresh() }
                Seg { icon: "eye"; on: Backend.previews; text: Backend.previews ? "Notices Show What They Say" : "Notices Hidden"; Accessible.name: text
                    tip: Backend.previews ? "The phone's notifications show here in full. Click to show only that one came." : "Only that a notification came is shown. Click to show what they say."
                    onClicked: Backend.setPreviews(!Backend.previews) } }
            Rectangle { id: body; anchors.horizontalCenter: parent.horizontalCenter; y: actions.height + 18; width: 176; height: Math.min(310, Math.max(196, phoneScroll.height - 184)); radius: Math.min(Theme.t.radiusPill, width / 5); color: Theme.t.menu_bg; border.width: 2; border.color: win.live ? Theme.t.accent : Theme.t.islandLine
                Rectangle { id: screen; anchors { fill: parent; margins: 9 } radius: Theme.t.radiusControl; color: Theme.t.island; clip: true
                    Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: parent.height * Math.max(0, win.dev.battery || 0) / 100; color: win.pick
                        Behavior on height { NumberAnimation { duration: 500; easing.type: Easing.OutCubic } } }
                    Rectangle { anchors.horizontalCenter: parent.horizontalCenter; y: 8; width: 54; height: 14; radius: Theme.t.radiusControl; color: Theme.t.menu_bg }
                    Column { anchors.centerIn: parent; spacing: 2
                        Label { anchors.horizontalCenter: parent.horizontalCenter; text: win.dev.battery >= 0 ? win.dev.battery + "%" : "–"; font.pixelSize: 38; font.weight: Font.Bold; color: Theme.t.accent }
                        Label { anchors.horizontalCenter: parent.horizontalCenter; secondary: true; font.pixelSize: 11; text: win.dev.battery >= 0 ? (win.dev.charging ? "charging" : "battery") : !win.dev.paired ? "not paired" : win.dev.here ? "connected" : "out of reach" } } } }
            Orb { visible: win.live; anchors { right: body.left; rightMargin: 44 } y: body.y + Math.max(0, (body.height - 220) / 2); icon: "send"; label: "Send Files"; hint: "Pictures, documents"; onClicked: { win.chosen = []; win.choosing = true } }
            Orb { visible: win.live; anchors { left: body.right; leftMargin: 44 } y: body.y + Math.max(0, (body.height - 220) / 2); icon: "bell"; label: "Ring It"; hint: "Find a lost phone"; onClicked: Backend.ring() }
            Orb { visible: win.live; anchors { right: body.left; rightMargin: 44 } y: body.y + body.height - height - Math.max(0, (body.height - 220) / 2); icon: "doc"; label: "Send Clipboard"; hint: "What you last copied"; onClicked: Backend.sendClipboard() }
            Orb { visible: win.live; anchors { left: body.right; leftMargin: 44 } y: body.y + body.height - height - Math.max(0, (body.height - 220) / 2); icon: "wifi"; label: "Ping"; hint: "Check they can talk"; onClicked: Backend.ping() }

            Column { id: details; anchors { horizontalCenter: parent.horizontalCenter; top: body.bottom; topMargin: 16 } width: Math.min(520, stage.width); spacing: 10
                Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; text: win.dev.name || ""; font.pixelSize: 22; font.weight: Font.Bold }
                Rectangle { visible: Backend.waiting.length > 0; width: parent.width; height: 50; radius: Theme.t.radiusCard; color: win.pick; border.width: 1; border.color: Theme.t.accent
                    Label { x: 20; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 220; elide: Text.ElideMiddle; text: Backend.waiting.length === 1 ? "Ready to send: " + Backend.waiting[0].name : "Ready to send: " + Backend.waiting.length + " files" }
                    Row { anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter } spacing: 6
                        Btn { height: 28; text: "Not Now"; Accessible.name: text; onClicked: Backend.dropWaiting() }
                        Btn { height: 28; primary: true; opacity: win.live ? 1 : 0.5; text: "Send"; Accessible.name: text; onClicked: Backend.sendWaiting() } } }
                Row { visible: win.live; width: parent.width; spacing: 8
                    TextBox { id: words; objectName: "words"; width: parent.width - 88; placeholder: "A note or a web address to send"; onAccepted: { Backend.sendText(text); text = "" } }
                    Btn { width: 80; text: "Send"; Accessible.name: text; onClicked: { Backend.sendText(words.text); words.text = "" } } }
                Label { visible: !win.live && !win.dev.pairing; width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true
                    text: !win.dev.paired ? "Pairing lets the two trust each other. Both screens show a code to compare; nothing is shared before that. Paired, the phone can send files, links and notifications, use this computer's mouse and keyboard and its clipboard, and its texts come here." : "Open KDE Connect on the phone and make sure both are on the same network." }
                // pairing: the code both screens show, to compare
                Column { visible: !!win.dev.pairing; width: parent.width; spacing: 6
                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; secondary: true; text: win.dev.pairing === "asking" ? (win.dev.name || "It") + " wants to pair. Check it shows" : "Accept it on " + (win.dev.name || "the phone") + ". Both should show" }
                    Label { visible: !!win.dev.key; anchors.horizontalCenter: parent.horizontalCenter; text: (win.dev.key || "").split("").join(" "); font.pixelSize: 26; font.weight: Font.Bold; font.family: "monospace"; color: Theme.t.accent } }
                Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: 8
                    Btn { visible: win.dev.pairing === "asking"; primary: true; text: "Pair"; Accessible.name: text; onClicked: Backend.accept(win.dev.id) }
                    Btn { visible: win.dev.pairing === "asking"; text: "Not Now"; Accessible.name: text; onClicked: Backend.decline(win.dev.id) }
                    Btn { visible: !win.dev.paired && !!win.dev.here && !win.dev.pairing; primary: true; text: "Pair"; Accessible.name: text; onClicked: Backend.pair(win.dev.id) }
                    Btn { visible: !!win.dev.paired; height: 26; text: "Unpair"; Accessible.name: text; onClicked: Backend.unpair(win.dev.id) } }
                Label { visible: win.live; width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true; font.pixelSize: 11; text: "Files the phone sends arrive in Downloads." } } }
    }
}
