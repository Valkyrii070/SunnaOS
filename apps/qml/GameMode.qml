import QtQuick

// Game Mode, "the doorway": one big way into Steam's big-screen interface (the Steam Deck's), what's ready for it,
// and Decky Loader's plugins for Steam's quick menu.
GlassWindow {
    id: win
    objectName: "gameModeWin"
    title: "Game Mode"; width: 620; height: 600; minimumWidth: 520; minimumHeight: 520; glow: "centre"; padTop: 60; padBottom: 14
    readonly property var st: Backend.state
    readonly property var decky: st.decky || ({})
    readonly property bool ready: st.steam !== "" && st.gamescope
    Connections { target: Backend; function onSaid(msg, bad) { toast.say(msg, bad) } }
    onActiveChanged: if (active) Backend.look()
    islands: [ Toast { id: toast; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 22 } } ]

    Flickable { anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; contentHeight: col.height + 16; clip: true
        Column { id: col; width: parent.width; spacing: 14
            // the doorway
            Rectangle { width: parent.width; height: 210; radius: 22; color: Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                Column { anchors.centerIn: parent; width: parent.width - 48; spacing: 10
                    Glyph { anchors.horizontalCenter: parent.horizontalCenter; name: "gamepad"; size: 40; ink: Theme.t.accent }
                    Label { anchors.horizontalCenter: parent.horizontalCenter; text: "Steam's big screen, like a Steam Deck"; font.pixelSize: 18; font.weight: Font.DemiBold }
                    Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                        text: "Made for a controller and a TV. Open apps close and the other screens go dark. To come back, choose Power › Switch to Desktop in Steam." }
                    Btn { objectName: "switchNow"; anchors.horizontalCenter: parent.horizontalCenter; primary: true; enabled: win.ready && win.st.setUp; opacity: enabled ? 1 : 0.45
                        text: "Switch to Game Mode"; onClicked: Backend.switchNow() } } }
            // what it needs
            Rectangle { width: parent.width; height: needCol.height + 24; radius: 18; color: Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                Column { id: needCol; x: 18; y: 12; width: parent.width - 36; spacing: 8
                    Row { spacing: 10; width: parent.width
                        Glyph { name: win.st.steam !== "" && win.st.setUp ? "check" : "info"; ink: win.st.steam !== "" && win.st.setUp ? Theme.t.accent : Theme.t.icon; anchors.verticalCenter: parent.verticalCenter }
                        Label { width: parent.width - 150; wrapMode: Text.WordWrap; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 13
                            text: win.st.steam === "" ? "Steam isn't installed."
                                : !win.st.setUp ? "Open Steam once here first: it fetches the rest of itself and asks you to sign in."
                                : "Steam is ready" + (win.st.steam === "flatpak" ? " (Flathub's)." : ".") }
                        Btn { visible: win.st.steam !== "" && !win.st.setUp; objectName: "openSteam"; text: "Open Steam"; onClicked: Backend.openSteam() } }
                    Row { visible: !win.st.gamescope; spacing: 10
                        Glyph { name: "info"; anchors.verticalCenter: parent.verticalCenter }
                        Label { text: "Valve's gamescope isn't installed, which Game Mode runs in."; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter } } } }
            // Decky Loader
            Rectangle { objectName: "decky"; width: parent.width; height: dkCol.height + 28; radius: 18; color: Theme.t.group; border.width: 1; border.color: Theme.t.islandLine
                Column { id: dkCol; x: 18; y: 14; width: parent.width - 36; spacing: 8
                    Row { width: parent.width; spacing: 10
                        Column { width: parent.width - 70; spacing: 3
                            Label { text: "Decky Loader"; font.pixelSize: 15; font.weight: Font.DemiBold }
                            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                                text: "Plugins in Steam's quick menu (the ••• button), from the Steam Deck's community: themes, sound, battery and frame-rate tools and more." } }
                        Toggle { objectName: "deckyOn"; visible: !!win.decky.installed; anchors.verticalCenter: parent.verticalCenter; on: !!win.decky.on
                            onToggled: function (v) { Backend.setDecky(v) } } }
                    Label { visible: !!win.decky.installed; width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 12
                        text: (win.decky.on ? "On: it starts with Game Mode" : "Off") + (win.decky.version ? " · " + win.decky.version : "")
                              + (win.decky.plugins && win.decky.plugins.length ? " · " + win.decky.plugins.length + (win.decky.plugins.length === 1 ? " plugin" : " plugins") : "") }
                    Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11
                        text: "It's made by SteamDeckHomebrew, not by Sunna or Valve. Here it runs as you rather than as the system, so the few plugins that need that don't work. "
                              + "While it's on, Steam lets programs on this computer talk to its interface (that's how Decky adds its menu)." }
                    Row { spacing: 8
                        Btn { objectName: "addDecky"; visible: !win.decky.installed; primary: true
                            text: Backend.busy >= 0 ? "Downloading… " + Math.round(Backend.busy * 100) + "%" : "Add Decky Loader"; enabled: Backend.busy < 0; onClicked: Backend.addDecky() }
                        Btn { visible: !!win.decky.installed; text: "Update"; enabled: Backend.busy < 0; onClicked: Backend.addDecky() }
                        Btn { visible: !!win.decky.installed; text: "Remove"; danger: true; onClicked: Backend.removeDecky() } } } } } }
}
