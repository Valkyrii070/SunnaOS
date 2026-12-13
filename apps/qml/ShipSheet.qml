import QtQuick

// Forge's Ship sheet (huginn_shipping.py): where a project's builds go on itch.io and on Steam, the tools that take
// them there and who's signed in, the next release's version and patch notes, a look over each build, and the
// releases so far. Shipping itself runs as a Build panel task (huginn_ship.py), so its words show there.
Item {
    id: sh
    property var sp: Backend.ship
    property var cfg: ({})                     // the set-up being edited: saved to .huginn-ship.json as it changes
    signal close()
    readonly property var t: sp ? sp.tools : ({})
    readonly property var used: (cfg.itch && cfg.itch.channels ? cfg.itch.channels.map(function (c) { return c.folder }) : [])
    function load() { cfg = JSON.parse(JSON.stringify(sp.config || {})); if (!cfg.itch) cfg.itch = { project: "", channels: [] }; if (!cfg.steam) cfg.steam = { app: "", branch: "", depots: [] }
                      verBox.text = sp.version; notesBox.many = sp.notes }
    function save() { sp.setConfig(cfg); cfg = JSON.parse(JSON.stringify(cfg)) }
    function channelFor(p) { return p === "windows" ? "windows" : p === "linux" ? "linux" : p === "mac" ? "mac" : p === "web" ? "html5" : p === "android" ? "android" : "" }
    onVisibleChanged: if (visible) load()
    Timer { id: saveSoon; interval: 600; onTriggered: sh.save() }
    Timer { id: nextSoon; interval: 600; onTriggered: sh.sp.setNext(verBox.text, notesBox.many, tagToggle.on) }

    Rectangle { anchors.fill: parent; color: Theme.t.scrim; MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onClicked: sh.close() } }
    Rectangle {
        id: card; objectName: "shipCard"; anchors.centerIn: parent; width: Math.min(parent.width - 60, 860); height: parent.height - 70; radius: 18
        color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        MouseArea { anchors.fill: parent }
        Label { x: 24; y: 18; text: "Ship"; font.pixelSize: 18; font.weight: Font.DemiBold }
        Label { x: 24; y: 44; width: parent.width - 100; elide: Text.ElideRight; secondary: true; font.pixelSize: 12
            text: "Your builds, to itch.io and Steam. The set-up is kept in .huginn-ship.json for your team; signing in stays yours." }
        Pressable { anchors { right: parent.right; rightMargin: 14; top: parent.top; topMargin: 14 } width: 30; height: 30; radius: 15; color: hovered ? Theme.t.hover : "transparent"; onClicked: sh.close()
            Glyph { anchors.centerIn: parent; name: "x"; size: 14; ink: Theme.t.icon } }

        component Section: Rectangle {
            default property alias stuff: secCol.data
            property string title: ""
            property string glyph: ""
            width: body.width; height: secCol.height + 28; radius: 14; color: Theme.t.hover
            Column { id: secCol; x: 16; y: 14; width: parent.width - 32; spacing: 10
                Row { spacing: 8
                    Glyph { name: parent.parent.parent.glyph; size: 16; ink: Theme.t.icon; anchors.verticalCenter: parent.verticalCenter; visible: name !== "" }
                    Label { text: parent.parent.parent.title; font.pixelSize: 14; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter } } }
        }
        component State: Rectangle {
            property bool good: false
            property string text: ""
            width: stLabel.width + 18; height: 24; radius: 12; color: good ? Qt.rgba(0.2, 0.75, 0.48, 0.16) : Qt.rgba(0.88, 0.64, 0.23, 0.16)
            Label { id: stLabel; anchors.centerIn: parent; text: parent.text; font.pixelSize: 11; font.weight: Font.Medium; color: parent.good ? Theme.t.successText : Theme.t.cautionText }
        }
        component FolderRow: Rectangle {
            id: fr
            property string folder: ""
            property string label: ""
            property alias value: valBox.text
            property string placeholder: ""
            signal edited()
            signal remove()
            width: parent.width; height: 40; radius: 10; color: Theme.t.island
            Glyph { x: 10; anchors.verticalCenter: parent.verticalCenter; name: "folder"; size: 14; ink: Theme.t.icon }
            Label { x: 32; anchors.verticalCenter: parent.verticalCenter; width: parent.width * 0.42; elide: Text.ElideMiddle; text: fr.folder; font.pixelSize: 12 }
            Label { x: parent.width * 0.42 + 40; anchors.verticalCenter: parent.verticalCenter; text: fr.label; secondary: true; font.pixelSize: 12 }
            TextBox { id: valBox; anchors { right: rm.left; rightMargin: 6; verticalCenter: parent.verticalCenter } width: parent.width * 0.32; height: 30; placeholder: fr.placeholder
                onEdited: fr.edited() }
            Pressable { id: rm; anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } width: 26; height: 26; radius: 13; color: hovered ? Theme.t.hover : "transparent"
                onClicked: fr.remove()
                Glyph { anchors.centerIn: parent; name: "x"; size: 11; ink: Theme.t.icon } }
        }
        component AddRow: Flow {
            id: ar
            property var taken: []
            signal pick(string folder, string platform)
            width: parent.width; spacing: 6
            Repeater { model: (sh.sp ? sh.sp.suggest : []).filter(function (x) { return ar.taken.indexOf(x.folder) < 0 })
                Pressable { required property var modelData; width: addLabel.width + 30; height: 28; radius: 14; color: hovered ? Theme.t.island : "transparent"
                    border.width: 1; border.color: Theme.t.islandLine; onClicked: ar.pick(modelData.folder, modelData.platform)
                    Glyph { x: 9; anchors.verticalCenter: parent.verticalCenter; name: "plus"; size: 11; ink: Theme.t.icon }
                    Label { id: addLabel; x: 24; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; text: parent.modelData.folder + (parent.modelData.there ? "" : " (not built yet)") } } }
            Pressable { width: chLabel.width + 30; height: 28; radius: 14; color: hovered ? Theme.t.island : "transparent"; border.width: 1; border.color: Theme.t.islandLine
                onClicked: Picker.openFolder("A build's folder", function (p) { if (p.length) ar.pick(p[0].indexOf(Backend.root + "/") === 0 ? p[0].slice(Backend.root.length + 1) : p[0], "") })
                Glyph { x: 9; anchors.verticalCenter: parent.verticalCenter; name: "folder"; size: 11; ink: Theme.t.icon }
                Label { id: chLabel; x: 24; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 11; text: "Another Folder…" } }
        }

        Flickable {
            objectName: "shipFlick"; anchors { fill: parent; topMargin: 76; bottomMargin: 66 } contentHeight: body.height + 20; clip: true; boundsBehavior: Flickable.StopAtBounds
            Column {
                id: body; x: 24; width: card.width - 48; spacing: 14
                // ---------------- the next release
                Section { title: "This release"; glyph: "tag"
                    Row { spacing: 10
                        Label { width: 90; anchors.verticalCenter: parent.verticalCenter; text: "Version" }
                        TextBox { id: verBox; objectName: "shipVersion"; width: 150; placeholder: "1.0.0"; onEdited: nextSoon.restart() }
                        Toggle { id: tagToggle; on: sh.sp ? sh.sp.tag : false; anchors.verticalCenter: parent.verticalCenter; onToggled: function (v) { on = v; nextSoon.restart() } }
                        Label { anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; text: "Tag the commit v" + (verBox.text || "…").replace(/^v/, "") + " once it's up" } }
                    Label { text: "Patch notes"; font.pixelSize: 12 }
                    TextBox { id: notesBox; objectName: "shipNotes"; width: parent.width; lines: 5; placeholder: "What changed. Forge starts it with the commits since the last release."; onEdited: nextSoon.restart() }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "On Steam the version and the first line become the build's description in Steamworks; on itch.io the version shows beside the build. "
                              + "Paste the notes into your store's update post." } }
                // ---------------- itch.io
                Section { objectName: "itchSection"; title: "itch.io"; glyph: "upload"
                    Flow { width: parent.width; spacing: 8
                        Label { visible: !sh.t.butler; width: parent.width - 140; wrapMode: Text.WordWrap; font.pixelSize: 12
                            text: "butler, itch.io's uploader, isn't here. It comes from itch.io's own server (itch.io doesn't publish a checksum for it; it must run to be kept)." }
                        Btn { objectName: "getButler"; visible: !sh.t.butler; text: sh.sp && sh.sp.busy === "butler" ? "Fetching…" : "Get butler"; onClicked: sh.sp.getButler() }
                        Label { visible: !!sh.t.butler; font.pixelSize: 12; text: "butler " + (sh.t.butlerVersion || ""); topPadding: 4 }
                        State { visible: !!sh.t.butler; good: !!sh.t.itchSignedIn; text: sh.t.itchSignedIn ? "Signed in" : "Not signed in" }
                        Btn { visible: !!sh.t.butler; text: sh.t.itchSignedIn ? "Sign In Again" : "Sign In"; onClicked: sh.sp.signInItch() }
                        Btn { visible: !!sh.t.butler && !sh.t.itchSignedIn; text: "I've Signed In"; onClicked: sh.sp.signedIn() } }
                    Row { spacing: 10
                        Label { width: 90; anchors.verticalCenter: parent.verticalCenter; text: "Project" }
                        TextBox { objectName: "itchProject"; width: 260; placeholder: "studio/game, as in its page's address"; text: sh.cfg.itch ? sh.cfg.itch.project : ""
                            onEdited: { sh.cfg.itch.project = text.trim().toLowerCase(); saveSoon.restart() } } }
                    Repeater { model: sh.cfg.itch ? sh.cfg.itch.channels : []
                        FolderRow { required property var modelData; required property int index; folder: modelData.folder; label: "→ channel"; value: modelData.channel; placeholder: "windows"
                            onEdited: { sh.cfg.itch.channels[index].channel = value.trim().toLowerCase(); saveSoon.restart() }
                            onRemove: { sh.cfg.itch.channels.splice(index, 1); sh.save() } } }
                    AddRow { taken: sh.used
                        onPick: function (folder, platform) { sh.cfg.itch.channels.push({ folder: folder, channel: sh.channelFor(platform) }); sh.save() } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "A channel named windows, linux, mac or android tags the build for that system on itch.io (html5 games are marked playable in the browser on the game's page). "
                              + "Only what changed goes up after the first time." } }
                // ---------------- Steam
                Section { objectName: "steamSection"; title: "Steam"; glyph: "gamepad"
                    Flow { width: parent.width; spacing: 8
                        Label { visible: !sh.t.steamcmd; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                            text: "steamcmd, Valve's uploader, isn't here. Get it from Valve's server (it fetches the rest of itself when you first sign in; using it means agreeing to the Steam Subscriber Agreement), "
                                  + "or use the one in your Steamworks SDK." }
                        Btn { objectName: "getSteamcmd"; visible: !sh.t.steamcmd; text: sh.sp && sh.sp.busy === "steamcmd" ? "Fetching…" : "Get steamcmd"; onClicked: sh.sp.getSteamcmd() }
                        Btn { visible: !sh.t.steamcmd; text: "Use My Steamworks SDK…"; onClicked: Picker.openFolder("The Steamworks SDK's folder (it has tools/ContentBuilder)", function (p) { if (p.length) sh.sp.setSdk(p[0]) }) }
                        Label { visible: !!sh.t.steamcmd; width: parent.width; elide: Text.ElideMiddle; font.pixelSize: 12; text: "steamcmd: " + (sh.t.steamcmd || "") } }
                    Row { spacing: 10
                        Label { width: 90; anchors.verticalCenter: parent.verticalCenter; text: "App ID" }
                        TextBox { objectName: "steamApp"; width: 140; placeholder: "1234560"; text: sh.cfg.steam ? sh.cfg.steam.app : ""
                            onEdited: { sh.cfg.steam.app = text.replace(/[^0-9]/g, ""); saveSoon.restart() } }
                        Label { anchors.verticalCenter: parent.verticalCenter; text: "Branch" }
                        TextBox { objectName: "steamBranch"; width: 140; placeholder: "beta"; text: sh.cfg.steam ? sh.cfg.steam.branch || "" : ""
                            onEdited: { sh.cfg.steam.branch = text.trim(); saveSoon.restart() } } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "The build goes up and is set live on that branch. Players get it from the default branch, and Valve only lets that be set live on Steamworks' site: leave Branch empty and do it there." }
                    Row { spacing: 10
                        Label { width: 90; anchors.verticalCenter: parent.verticalCenter; text: "Account" }
                        TextBox { objectName: "steamLogin"; width: 200; placeholder: "the Steam account that uploads"; text: sh.t.login || ""; onAccepted: sh.sp.setLogin(text); onEdited: loginSoon.restart()
                            Timer { id: loginSoon; interval: 800; onTriggered: sh.sp.setLogin(parent.text) } }
                        State { visible: !!sh.t.steamcmd && !!sh.t.login; anchors.verticalCenter: parent.verticalCenter; good: !!sh.t.steamSignedIn; text: sh.t.steamSignedIn ? "Remembered" : "Not signed in" }
                        Btn { visible: !!sh.t.steamcmd && !!sh.t.login; text: sh.t.steamSignedIn ? "Sign In Again" : "Sign In"; onClicked: sh.sp.signInSteam() }
                        Btn { visible: !!sh.t.steamcmd && !!sh.t.login && !sh.t.steamSignedIn; text: "I've Signed In"; onClicked: sh.sp.signedIn() } }
                    Repeater { model: sh.cfg.steam ? sh.cfg.steam.depots : []
                        FolderRow { required property var modelData; required property int index; folder: modelData.folder; label: "→ depot"; value: modelData.depot; placeholder: "1234561"
                            onEdited: { sh.cfg.steam.depots[index].depot = value.replace(/[^0-9]/g, ""); saveSoon.restart() }
                            onRemove: { sh.cfg.steam.depots.splice(index, 1); sh.save() } } }
                    AddRow { taken: sh.cfg.steam && sh.cfg.steam.depots ? sh.cfg.steam.depots.map(function (d) { return d.folder }) : []
                        onPick: function (folder, platform) { sh.cfg.steam.depots.push({ folder: folder, depot: "", platform: platform }); sh.save() } }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "Each folder goes into its depot (Steamworks › SteamPipe › Depots). The account needs Edit App Metadata and Publish permissions there." } }
                // ---------------- a look over
                Section { title: "Before it goes"; glyph: "check"
                    Row { spacing: 8
                        Btn { objectName: "lookOver"; text: "Look Them Over"; onClicked: sh.sp.lookOver() }
                        Label { anchors.verticalCenter: parent.verticalCenter; secondary: true; font.pixelSize: 11; text: "Each folder: there, not empty, a program for its system, nothing that shouldn't ship." } }
                    Repeater { model: sh.sp ? sh.sp.checks : []
                        Row { required property var modelData; spacing: 8; width: body.width - 32
                            Glyph { name: modelData.level === "error" ? "error" : modelData.level === "warning" ? "warning" : modelData.level === "ok" ? "okcircle" : "info"; size: 14
                                ink: modelData.level === "error" ? Theme.t.danger : modelData.level === "warning" ? Theme.t.caution : modelData.level === "ok" ? Theme.t.success : Theme.t.icon }
                            Label { width: parent.width - 22; wrapMode: Text.WordWrap; font.pixelSize: 12
                                text: modelData.folder + " → " + modelData.to + " (" + modelData.files + " files, " + modelData.size + "): " + modelData.text } } } }
                // ---------------- releases so far
                Section { visible: !!sh.sp && sh.sp.releases.length > 0; title: "Releases"; glyph: "history"
                    Repeater { model: sh.sp ? sh.sp.releases : []
                        Column { required property var modelData; width: body.width - 32; spacing: 2
                            Label { text: modelData.version + "  ·  " + modelData.whenWords + (modelData.commit ? "  ·  " + modelData.commit.slice(0, 7) : ""); font.pixelSize: 12; font.weight: Font.Medium }
                            Repeater { model: modelData.results
                                Label { required property var modelData; width: body.width - 32; wrapMode: Text.WordWrap; font.pixelSize: 11; color: modelData.ok ? Theme.t.text_secondary : Theme.t.danger
                                    text: (modelData.ok ? "✓ " : "✗ ") + modelData.words } } } } }
            }
        }
        // ---------------- the buttons that ship
        Row {
            anchors { right: parent.right; rightMargin: 22; bottom: parent.bottom; bottomMargin: 16 } spacing: 8
            readonly property var r: sh.sp ? sh.sp.ready : ({})
            Btn { objectName: "shipCheck"; visible: !!parent.r.itch || !!parent.r.steam; text: "Check What Would Ship"; onClicked: sh.sp.ship("check") }
            Btn { objectName: "shipItch"; visible: !!parent.r.itch; primary: !parent.r.steam; text: "Ship to itch.io"; enabled: !!sh.t.butler; onClicked: sh.sp.ship("itch") }
            Btn { objectName: "shipSteam"; visible: !!parent.r.steam; primary: !parent.r.itch; text: "Ship to Steam"; enabled: !!sh.t.steamcmd; onClicked: sh.sp.ship("steam") }
            Btn { objectName: "shipAll"; visible: !!parent.r.itch && !!parent.r.steam; primary: true; text: "Ship Everywhere"; enabled: !!sh.t.butler && !!sh.t.steamcmd; onClicked: sh.sp.ship("all") }
        }
        Label { anchors { left: parent.left; leftMargin: 24; bottom: parent.bottom; bottomMargin: 24 } width: parent.width * 0.38; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
            text: "It runs in the Build panel below; Stop stops it." }
    }
}
