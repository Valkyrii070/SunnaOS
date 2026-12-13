import QtQuick

// Software Update: the state in one big card (up to date, or what's waiting and the button that does it all),
// then what's waiting grouped by where it comes from, then automatic updates and Huginn's own version.
Column {
    id: pg
    width: parent ? parent.width : 600; spacing: 18
    readonly property bool have: typeof Updates !== "undefined"
    readonly property var items: have ? Updates.items : []
    readonly property var visibleItems: items.filter(function (i) { return !i.runtime })
    readonly property int security: items.filter(function (i) { return i.security }).length
    readonly property bool working: have && Updates.phase === "installing"
    readonly property bool checking: have && Updates.phase === "checking"
    readonly property bool problem: have && !checking && !working && (Updates.problem || "") !== ""
    property bool allSystem: false
    readonly property var groups: [
        { kind: "system", title: "System", sub: "Ubuntu's packages: the kernel, drivers, the browser engine and every library", glyph: "cpu", tile: "#1E40AF" },
        { kind: "app", title: "Apps", sub: "From Flathub", glyph: "apps", tile: "#0A8071" },
        { kind: "os", title: "Sunna OS", sub: "The desktop, every Sunna app and the system's own files", glyph: "desktop", tile: "#B4491F" },
        { kind: "huginn", title: "Huginn", sub: "The browser, from its own repository", glyph: "globe", tile: "#5A3FE0" },
        { kind: "firmware", title: "Firmware", sub: "This computer's own firmware and devices (needs a restart)", glyph: "bolt", tile: "#C46A00" } ]
    Rectangle { width: parent.width; height: 150; radius: Theme.t.radiusCard; color: Theme.t.group; border.width: 1; border.color: Theme.t.separator; clip: true
        Rectangle { x: parent.width - 220; y: -60; width: 300; height: 300; radius: 150; opacity: 0.22
            gradient: Gradient { GradientStop { position: 0; color: pg.visibleItems.length ? "#4C8DFF" : (Theme.t.success || Theme.t.accent) } GradientStop { position: 1; color: "transparent" } } }
        Rectangle { x: 24; width: 72; height: 72; radius: 36; anchors.verticalCenter: parent.verticalCenter
            color: pg.visibleItems.length || pg.working || pg.checking ? Qt.rgba(0.3, 0.55, 1, 0.18) : pg.problem ? Qt.rgba(0.96, 0.62, 0.04, 0.18) : Qt.rgba(0.15, 0.76, 0.5, 0.18)
            Glyph { id: bigMark; anchors.centerIn: parent; name: pg.visibleItems.length || pg.working || pg.checking ? "refresh" : pg.problem ? "warning" : "check"; size: 38; ink: pg.visibleItems.length || pg.working || pg.checking ? "#4C8DFF" : pg.problem ? (Theme.t.caution || Theme.t.danger) : (Theme.t.success || Theme.t.accent)
                // turns the way its arrow points (anticlockwise), and comes to rest upright when the work is done
                RotationAnimation on rotation { id: turning; running: pg.working || pg.checking; loops: Animation.Infinite; from: 360; to: 0; duration: 1400
                    onRunningChanged: if (!running) bigMark.rotation = 0 } } }      // (an animation has no parent: by its id)
        Column { x: 116; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 116 - 200; spacing: 4
            Label { font.pixelSize: 21; font.weight: Font.Light
                text: !pg.have ? "Software Update isn't available" : pg.checking ? "Looking for updates…" : pg.working ? "Updating…" : pg.visibleItems.length ? pg.visibleItems.length + (pg.visibleItems.length === 1 ? " update is ready" : " updates are ready") : pg.problem ? "Couldn't look for every update" : "Everything is up to date" }
            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true
                text: !pg.have ? "" : pg.working ? Updates.line : pg.visibleItems.length ? (pg.security ? pg.security + " fix" + (pg.security === 1 ? "es a" : "") + " security problem" + (pg.security === 1 ? "" : "s") + ". " : "") + "Last looked " + Updates.checked.toLowerCase() + "." : pg.problem ? Updates.problem + " Try Check Now again." : "Last looked " + Updates.checked.toLowerCase() + "." }
            Meter { visible: pg.working; width: parent.width; value: pg.have ? Updates.progress : 0; fill: "#4C8DFF" } }
        Column { anchors { right: parent.right; rightMargin: 22; verticalCenter: parent.verticalCenter } spacing: 8
            Btn { Accessible.name: text; visible: pg.have && pg.visibleItems.length > 0 && !pg.working; primary: true; text: "Update All"; onClicked: Updates.install("all") }
            Btn { Accessible.name: text; visible: pg.have && !pg.working; text: pg.checking ? "Looking…" : "Check Now"; enabled: !pg.checking; onClicked: Updates.look(true) }
            Btn { Accessible.name: text; visible: pg.working; text: "Stop"; onClicked: Updates.stop() } } }
    Rectangle { visible: pg.have && Updates.restart; width: parent.width; height: 58; radius: Theme.t.radiusCard; color: Qt.rgba(0.96, 0.62, 0.04, 0.16); border.width: 1; border.color: Qt.rgba(0.96, 0.62, 0.04, 0.5)
        Glyph { x: 18; anchors.verticalCenter: parent.verticalCenter; name: "refresh"; size: 20; ink: Theme.t.caution || Theme.t.danger }
        Label { x: 50; anchors.verticalCenter: parent.verticalCenter; text: "Restart to finish updating: the new system parts start being used then." }
        Btn { Accessible.name: text; anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } text: "Restart"; onClicked: win.confirm("Restart now?", "Save your work first: open apps close.", "Restart", function () { Updates.restartNow() }, false) } }
    Repeater { model: pg.groups
        SetCard { required property var modelData
            readonly property var mine: pg.visibleItems.filter(function (i) { return i.kind === modelData.kind })
            visible: mine.length > 0; title: modelData.title
            SetRow { title: modelData.title + " · " + mine.length + (mine.length === 1 ? " update" : " updates"); sub: modelData.sub; glyph: modelData.glyph; tile: modelData.tile
                Btn { Accessible.name: text; text: "Update"; enabled: !pg.working; onClicked: Updates.install(modelData.kind) } }
            Repeater { model: modelData.kind === "system" && !pg.allSystem ? mine.slice(0, 5) : mine
                SetRow { required property var modelData; title: modelData.name
                    sub: (modelData.from ? modelData.from + " → " : "") + modelData.version + (modelData.note ? " · " + modelData.note : "")
                    Row { spacing: 8
                        Rectangle { visible: !!modelData.security; height: 20; width: sec.width + 14; radius: 6; color: Qt.rgba(0.85, 0.2, 0.25, 0.16); anchors.verticalCenter: parent.verticalCenter
                            Label { id: sec; anchors.centerIn: parent; text: "Security"; color: Theme.t.danger; font.pixelSize: 10; font.weight: Font.DemiBold } }
                        Btn { Accessible.name: text; visible: modelData.kind === "app"; text: "Update"; enabled: !pg.working; onClicked: Updates.install(modelData.id) } } } }
            SetRow { visible: modelData.kind === "system" && mine.length > 5; title: pg.allSystem ? "Show fewer" : "Show all " + mine.length; chevron: true; onClicked: pg.allSystem = !pg.allSystem } } }
    SetCard { title: "Automatic updates"; note: "Apps and Huginn update by themselves. System updates and Sunna OS itself are downloaded and go in the next time you restart, so nothing changes under a program you're using."
        SetRow { title: "Keep this computer up to date by itself"; glyph: "refresh"; tile: "#1E40AF"; Toggle { on: Settings.autoUpdate; onToggled: function (v) { Settings.set("autoUpdate", v ? "true" : "false"); if (pg.have) Updates.osSetAuto(v) } } } }
    // Huginn OS itself: which version this is, one fetched and waiting for the restart, what it changes, going back
    SetCard { id: osCard; objectName: "osCard"; visible: pg.have; title: "Sunna OS"
        readonly property var os: pg.have ? Updates.os : ({})
        note: !os.known ? "This system was installed before Sunna OS could update itself. Install the newest image once: after that the desktop, the apps and the system's own files arrive here, with no new installation."
              : os.live ? "This is Sunna OS running from the installation drive. An installed system keeps itself up to date."
              : "The desktop, every Sunna app, the look and the system's own files, from the same place the system was built from. A new version is fetched and checked in the background and put in place when the computer starts, before you sign in, so nothing changes under an app you're using."
        SetRow { visible: !!osCard.os.known; title: "Version"; sub: osCard.os.applied && osCard.os.applied.undone ? "You went back to this version" : osCard.os.applied && osCard.os.applied.date === osCard.os.date ? "Updated by Software Update" : "The version that came with the system"
            Label { text: (osCard.os.date || "") + (osCard.os.commit ? " · " + osCard.os.commit : ""); secondary: true; font.family: Theme.t.fontMono } }
        // fetched and set for the next start-up; or fetched, tried at a start-up and not put in (why is said, and a
        // restart wouldn't change that: it is tried again here instead, where what goes wrong can be seen)
        readonly property bool stuck: !!(os.staged && os.staged.commit && os.problem) && os.ready === false
        Item {
            objectName: "osStaged"
            visible: !!(osCard.os.staged && osCard.os.staged.commit)
            width: parent.width; height: stateDetails.height + 24
            Rectangle { x: 16; width: parent.width - 16; height: 1; color: Theme.t.separator }
            Column {
                id: stateDetails
                x: 16; y: 12; width: parent.width - 32; spacing: 8
                Label { width: parent.width; wrapMode: Text.Wrap; font.weight: Font.DemiBold
                    text: (osCard.stuck ? "Not put in yet: " : osCard.os.ready ? "Ready: " : "Fetched: ") + (osCard.os.staged ? osCard.os.staged.date + " · " + osCard.os.staged.commit : "") }
                Label { width: parent.width; wrapMode: Text.Wrap; secondary: true
                    text: osCard.stuck ? osCard.os.problem
                        : osCard.os.ready ? "The update will install the next time you restart, before you sign in."
                        : "The update has been downloaded. Choose Restart Later to set it to install at your next restart." }
                Label { width: parent.width; wrapMode: Text.Wrap; secondary: true; visible: text !== ""
                    text: osCard.stuck || !osCard.os.staged ? ""
                        : osCard.os.staged.news && osCard.os.staged.news.length ? osCard.os.staged.news.slice(0, 4).join("  ·  ") : osCard.os.staged.title || "" }
                Flow {
                    width: parent.width; spacing: 8
                    Btn { Accessible.name: text; objectName: "osRestart"; visible: !!osCard.os.ready; primary: true; enabled: !pg.working; text: "Restart Now"
                        onClicked: win.confirm("Restart now?", "Save your work first. Your apps will close and the update will install before you sign in again.", "Restart Now", function () { Updates.restartNow() }) }
                    Btn { Accessible.name: text; objectName: "osFinish"; primary: osCard.stuck; text: osCard.stuck ? "Try Again" : "Restart Later"; enabled: !pg.working
                        onClicked: {
                            if (osCard.stuck)
                                win.confirm("Try installing Sunna OS again?", "You can keep using your computer. Reopen Sunna apps to use their updated versions, and sign out and back in to use the updated desktop.", "Try Again", function () { Updates.osTryAgain() })
                            else
                                Updates.osRestartLater()
                        } }
                }
            }
        }
        SetRow { visible: !!(osCard.os.applied && osCard.os.applied.kept && osCard.os.applied.kept.length); title: "Left as you changed them"; sub: osCard.os.applied && osCard.os.applied.kept ? osCard.os.applied.kept.join(", ") : "" }
        SetRow { visible: !!osCard.os.problem && !osCard.stuck; title: "The last try didn't work"; sub: osCard.os.problem || "" }
        SetRow { objectName: "osBack"; visible: !!osCard.os.canGoBack; title: "Go back to the version before"; sub: "If the newest one gives you trouble. It isn't taken again by itself."
            Btn { Accessible.name: text; text: "Go Back"; enabled: !pg.working; onClicked: win.confirm("Go back to the Sunna OS before this one?", "The desktop, the apps and the system's own files go back to how they were before the last update. Your files and settings aren't touched.", "Go Back", function () { Updates.osGoBack() }) } } }
    // The Ubuntu under Huginn OS: it moves to the next release in place (huginn_release.py), once Huginn OS has been
    // checked on it. Fetched in the background; it goes in at a restart the person chooses, a restore point first.
    SetCard { id: ubCard; objectName: "ubuntuCard"; visible: pg.have && !!ub.known; title: "Ubuntu"
        readonly property var ub: pg.have ? Updates.ubuntu : ({})
        readonly property var now: ub.now || ({})
        readonly property var nxt: ub.next || null
        readonly property var staged: ub.staged || null
        readonly property var last: ub.last || ({})
        function gb(n) { return n > 0 ? (n / 1e9).toFixed(1) + " GB" : "" }
        function rel(r) { return r ? "Ubuntu " + (r.version || r.name) + (r.lts ? " LTS" : "") : "" }
        note: "Sunna OS runs on Ubuntu and moves to each new release in place: your files, apps and settings stay. A release is offered once Sunna OS has been checked on it. It is fetched in the background and goes in when you choose, at a restart, with a restore point first so you can go back."
        SetRow { title: "This computer"; sub: ubCard.now.lts ? "A long-term release" : ubCard.now.version ? "Each release is looked after for nine months" : ""
            Label { text: ubCard.rel(ubCard.now) || (ubCard.now.name || ""); secondary: true } }
        SetRow { objectName: "ubuntuTrack"; title: "Follow"
            sub: ubCard.ub.track === "lts" ? "Every two years, to the next long-term release" : ubCard.ub.track === "stay" ? "Stays on this release. It is looked after until its support ends" : "Every six months: the newest drivers, graphics and kernel"
            SetChoice { each: 104; options: [["every", "Each release"], ["lts", "Long-term"], ["stay", "Stay"]]; value: ubCard.ub.track || "every"
                onPicked: function (v) { if (v !== ubCard.ub.track) Updates.ubuntuTrack(v) } } }
        SetRow { objectName: "ubuntuOffer"; visible: !!ubCard.nxt && !ubCard.staged; title: ubCard.rel(ubCard.nxt) + " is available"
            sub: "Sunna OS has been checked on it. It's fetched by itself when automatic updates are on, or now."
            Btn { Accessible.name: text; text: "Get It Ready"; enabled: !pg.working; onClicked: Updates.ubuntuGetReady() } }
        SetRow { objectName: "ubuntuReady"; visible: !!ubCard.staged && !ubCard.ub.set; title: "Ready: " + ubCard.rel(ubCard.staged)
            sub: ubCard.staged ? (ubCard.staged.upgrade || 0) + " packages updated, " + (ubCard.staged.new || 0) + " new, fetched (" + ubCard.gb(ubCard.staged.download) + "). Goes in at a restart, in about half an hour, with a restore point first." : ""
            Btn { Accessible.name: text; primary: true; text: "Move When I Restart"; enabled: !pg.working
                onClicked: win.confirm("Move to " + ubCard.rel(ubCard.staged) + " at the next restart?", "It takes about half an hour, before the desktop starts: keep the computer plugged in. A restore point is made first. If the move doesn't work, the computer goes back to how it is now by itself." + (ubCard.staged && ubCard.staged.others && ubCard.staged.others.length ? " Other software sources (" + ubCard.staged.others.map(function (o) { return o.split("/").pop() }).join(", ") + ") are turned off for the move: turn them on again once they have a version for it." : ""), "Move When I Restart", function () { Updates.ubuntuMoveAtRestart() }) } }
        SetRow { objectName: "ubuntuSet"; visible: !!ubCard.staged && !!ubCard.ub.set; title: ubCard.rel(ubCard.staged) + " goes in at the next restart"; sub: "About half an hour, before the desktop starts. Keep the computer plugged in."; glyph: "refresh"; tile: "#C46A00"
            Row { spacing: 8
                Btn { Accessible.name: text; text: "Not Now"; enabled: !pg.working; onClicked: Updates.ubuntuCancel() }
                Btn { Accessible.name: text; primary: true; text: "Restart"; onClicked: win.confirm("Restart and move to " + ubCard.rel(ubCard.staged) + "?", "Save your work first: open apps close. The move takes about half an hour.", "Restart", function () { Updates.restartNow() }) } } }
        SetRow { visible: !!ubCard.last.moved; title: "Moved to Ubuntu " + (ubCard.last.version || ""); glyph: "check"; tile: "#0A8071"
            sub: "From Ubuntu " + (ubCard.last.from || "") + ". The restore point “Before Ubuntu " + (ubCard.last.version || "") + "” takes it back if you need to." + (ubCard.last.others && ubCard.last.others.length ? " Turned off for the move: " + ubCard.last.others.map(function (o) { return o.split("/").pop() }).join(", ") + "." : "") }
        SetRow { visible: ubCard.last.moved === false; title: "The move to Ubuntu " + (ubCard.last.version || "") + " didn't work"; glyph: "warning"; tile: "#8A3B3B"
            sub: (ubCard.last.back ? "The computer went back to how it was before by itself. " : "") + (ubCard.last.why || "") }
        SetRow { visible: !!ubCard.ub.problem; title: "The last try didn't work"; sub: ubCard.ub.problem || "" } }
    SetCard { visible: pg.have; title: "Huginn"
        SetRow { title: "Version"; sub: pg.have ? (Updates.huginn.yours ? "Updated by Software Update" : "The version that came with the system") : ""
            Label { text: pg.have ? Updates.huginn.date + " · " + Updates.huginn.commit : ""; secondary: true; font.family: Theme.t.fontMono } }
        SetRow { visible: pg.have && Updates.huginn.canGoBack; title: "Go back to the version before"; sub: "If the newest one gives you trouble"
            Btn { Accessible.name: text; text: "Go Back"; onClicked: Updates.goBack() } } }
    // Restore points: a copy of the system (not your files) before each update, to go back to here or from the
    // start-up menu (huginn-snapshot). Only on a computer Huginn OS was installed on, which puts the system on btrfs.
    readonly property var restore: have ? Updates.restore : ({})
    SetCard { visible: pg.have && !!pg.restore.available; title: "Restore points"
        note: "Before every update, Sunna OS keeps a copy of the system as it was: the apps, drivers and settings, not your files. If an update gives you trouble, go back to one here, or pick \"Sunna OS restore points\" in the start-up menu if the computer won't start. Your files in your home folder stay as they are."
        SetRow { visible: (pg.restore.pending || 0) > 0; title: "Restart to finish going back"; sub: "The system will be as it was then. What you have now is kept, in case you want it back."; glyph: "refresh"; tile: "#C46A00"
            Btn { Accessible.name: text; primary: true; text: "Restart"; onClicked: win.confirm("Restart now?", "Save your work first: open apps close.", "Restart", function () { Updates.restartNow() }, false) } }
        SetRow { visible: (pg.restore.undone || 0) > 0 && !(pg.restore.pending > 0); title: "This computer went back to restore point " + (pg.restore.undone || ""); sub: "Updates you install from now on make new restore points as usual."; glyph: "check"; tile: "#0A8071" }
        Repeater { model: pg.restore.points || []
            SetRow { required property var modelData
                title: modelData.when; sub: modelData.reason + (modelData.mine ? " · kept until you remove it" : "")
                glyph: modelData.mine ? "pin" : "clock"; tile: modelData.mine ? "#5A3FE0" : "#475569"
                Row { spacing: 8
                    Btn { Accessible.name: text; text: "Go Back to This"; enabled: !pg.restore.busy && !(pg.restore.pending > 0)
                        onClicked: win.confirm("Go back to " + modelData.when.toLowerCase() + "?", "The system goes back to how it was then, after a restart: apps installed or updated since are gone or older again. Your files aren't touched, and what you have now is kept in case you want it back.", "Go Back", function () { Updates.undoTo(modelData.n) }, true) }
                    Btn { Accessible.name: text; visible: modelData.mine; text: "Remove"; enabled: !pg.restore.busy
                        onClicked: win.confirm("Remove this restore point?", modelData.reason + ", " + modelData.when.toLowerCase() + ". You can't go back to it after this.", "Remove", function () { Updates.forgetPoint(modelData.n) }, true) } } } }
        SetRow { visible: (pg.restore.points || []).length === 0; title: "No restore points yet"; sub: "The first one is made before the next update." }
        SetRow { title: pg.restore.busy === "making" ? "Making a restore point…" : "Make a restore point now"; sub: "Before you change something big yourself. Kept until you remove it."; glyph: "plus"; tile: "#1E40AF"
            Btn { Accessible.name: text; text: "Make One"; enabled: !pg.restore.busy; onClicked: Updates.makeRestorePoint() } }
        SetRow { visible: (pg.restore.leftovers || []).length > 0; title: "What going back left behind"; sub: "The system as it was before you went back (" + (pg.restore.leftovers || []).length + "). Remove it once everything works, to free the space."; glyph: "trash"; tile: "#8A3B3B"
            Btn { Accessible.name: text; text: "Remove"; enabled: !pg.restore.busy; onClicked: Updates.tidyRestore() } } }
}
