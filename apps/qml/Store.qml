import QtQuick

// App Store. A sidebar of places (Today, Kits, the categories, your apps), and pages that need no one to write them
// each week: Today is the kit of the week, the App of the Week (a list written once) and Flathub's own lists of
// what's trending and new; Kits start from Huginn OS's own apps and add only what they don't do (huginn_storefront.py).
// An app's page leads with a band in its colour, the one button, and where it comes from (Flathub or Ubuntu).
GlassWindow {
    id: win
    title: "App Store"; glow: "bottom"; padTop: 60
    readonly property bool narrow: width < 900
    sidebarWidth: narrow ? 60 : 206
    property string view: "today"                  // today | kits | browse | library
    property string libFilter: "all"               // all | updates | flathub | deb | web
    property string notice: ""
    property var asking: null                      // the app waiting for "Remove?" to be answered
    property var kitAsk: null                      // the kit waiting for "Get these?": {kit, ids, names}
    property var ticks: ({})                       // a kit's apps ticked or not: "kit/app" -> bool
    property bool more: false
    readonly property var appUpdates: typeof Updates !== "undefined" ? Updates.items.filter(function (i) { return i.kind === "app" && !i.runtime }) : []
    readonly property var runtimeUpdates: typeof Updates !== "undefined" ? Updates.items.filter(function (i) { return i.kind === "app" && i.runtime }) : []
    readonly property var app: Backend.current
    readonly property bool detail: !!app.id
    readonly property bool searching: search.text !== ""
    property string source: "flathub"              // where the app on its page would come from
    property string shownId: ""
    onAppChanged: { more = false; if (app.id !== shownId) { shownId = app.id || ""; source = app.prefer || "flathub" } }
    Connections { target: Backend; function onFailed(msg) { win.notice = msg; hide.restart() } }
    Timer { id: hide; interval: 7000; onTriggered: win.notice = "" }
    readonly property var tones: ["#563AD1", "#AE4518", "#0A8071", "#2361AE", "#3A4047", "#C46A00", "#7B61FF", "#D93A3F"]
    function tone(s) { var h = 0; s = s || ""; for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 997; return tones[h % tones.length] }
    function go(v) { Backend.show(""); search.text = ""; view = v; if (v === "library") Backend.setCategory("Installed") }
    function browse(name) { Backend.show(""); search.text = ""; view = "browse"; Backend.setCategory(name) }
    function ticked(kit, a) { var k = kit.id + "/" + a.id; return ticks[k] !== undefined ? ticks[k] : !a.optional }
    function tick(kit, a) { var t = Object.assign({}, ticks); t[kit.id + "/" + a.id] = !ticked(kit, a); ticks = t }
    function chosen(kit) { return (kit.apps || []).filter(function (a) { return !a.installed && win.ticked(kit, a) }) }
    function askKit(kit) { var c = chosen(kit); if (c.length) kitAsk = { kit: kit, ids: c.map(function (a) { return a.id }), names: c.map(function (a) { return a.name }) } }
    function kitButton(kit) { var c = chosen(kit); return c.length === 0 ? "All Here" : c.length === 1 ? "Get " + c[0].name : "Get " + c.length + " Apps" }
    function updateFor(id) { for (var i = 0; i < appUpdates.length; i++) if (appUpdates[i].app === id) return appUpdates[i]; return null }
    function kitsWith(id) { return Backend.kits.filter(function (k) { return k.apps.some(function (a) { return a.id === id }) }) }

    component Icon: Rectangle { property var item; property int size: 56
        width: size; height: size; radius: item && item.web ? size / 2 : size * 0.225; color: item && item.icon ? "transparent" : win.tone(item ? item.name : "")
        Image { visible: !!(parent.item && parent.item.icon); anchors.fill: parent; source: parent.item && parent.item.icon ? parent.item.icon : ""; sourceSize.width: 256; sourceSize.height: 256; fillMode: Image.PreserveAspectFit; asynchronous: true }
        Label { visible: !(parent.item && parent.item.icon); anchors.centerIn: parent; text: parent.item && parent.item.name ? parent.item.name.charAt(0) : ""; color: "#FFFFFF"; font.weight: Font.Bold; font.pixelSize: parent.size * 0.42 } }
    // The one button: Get, Open, or what is happening right now.
    component Get: Btn { property var item; property bool strong: false; property string from: ""
        readonly property bool working: !!item && Backend.busy === item.id
        readonly property bool waiting: !!item && Backend.queued.indexOf(item.id) >= 0     // queued behind another install
        pill: !strong; primary: strong; height: strong ? 36 : 30; radius: height / 2
        text: working ? "Working…" : waiting ? "Waiting" : (item && item.installed ? "Open" : "Get"); opacity: working || waiting ? 0.6 : 1
        onClicked: if (waiting) Backend.unqueue(item.id); else if (!working && item) item.installed ? Backend.launch(item.id) : Backend.installFrom(item.id, from || item.prefer || "flathub") }
    component Badge: Row { property var item; spacing: 4; visible: !!item && (!!item.verified || !!item.web)
        Glyph { name: parent.item && parent.item.web ? "wifi" : "check"; size: 12; ink: parent.item && parent.item.web ? Theme.t.text_secondary : Theme.t.accent; anchors.verticalCenter: parent.verticalCenter }
        Label { text: parent.item && parent.item.web ? "Web app" : "Verified developer"; color: parent.item && parent.item.web ? Theme.t.text_secondary : Theme.t.accent; font.pixelSize: 11 } }
    component Eyebrow: Label { font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 1; color: Theme.t.accent }
    component Heading: Label { font.pixelSize: 19; font.weight: Font.Bold; bottomPadding: 2 }
    // An app as a row (a short list in a card).
    component AppRow: Item { id: row; property var item; property bool divider: true; height: 64
        MouseArea { anchors.fill: parent; onClicked: Backend.show(row.item.id) }
        Icon { anchors.verticalCenter: parent.verticalCenter; item: row.item; size: 44 }
        Label { x: 58; y: 12; width: parent.width - 58 - 86; text: row.item.name; font.weight: Font.DemiBold; elide: Text.ElideRight }
        Label { x: 58; y: 32; width: parent.width - 58 - 86; text: row.item.summary; secondary: true; font.pixelSize: 12; elide: Text.ElideRight }
        Get { item: row.item; anchors { right: parent.right; verticalCenter: parent.verticalCenter } }
        Rectangle { visible: row.divider; x: 58; anchors.bottom: parent.bottom; width: parent.width - 58; height: 1; color: Theme.t.separator } }
    // An app as a card on a shelf.
    component AppTile: Pressable { id: tile; property var item; width: 160; height: 200; radius: 14
        color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.separator
        onClicked: Backend.show(tile.item.id)
        Icon { y: 18; anchors.horizontalCenter: parent.horizontalCenter; item: tile.item; size: 64 }
        Label { y: 94; x: 10; width: parent.width - 20; horizontalAlignment: Text.AlignHCenter; text: tile.item.name; font.weight: Font.DemiBold; elide: Text.ElideRight }
        Label { y: 114; x: 10; width: parent.width - 20; horizontalAlignment: Text.AlignHCenter; text: tile.item.summary; secondary: true; font.pixelSize: 11; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; lineHeight: 1.15 }
        Get { item: tile.item; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 14 } } }
    component Shelf: Column { id: shelf; property string title; property var items: []; property int cap: 99; width: parent.width; spacing: 12; visible: items.length > 0
        readonly property int cols: Math.max(1, Math.floor((width + 14) / 174))
        Heading { text: shelf.title }
        Flow { width: shelf.width; spacing: 14
            Repeater { model: shelf.items.slice(0, Math.min(shelf.cap, shelf.cols * Math.ceil(Math.min(shelf.cap, shelf.items.length) / shelf.cols)))
                AppTile { required property var modelData; item: modelData; width: (shelf.width - 14 * (shelf.cols - 1)) / shelf.cols } } } }
    // One of Huginn's own apps in a kit: its own icon, ringed, and Open (or, left out when Huginn was installed, Add back).
    component OwnChip: Column { id: oc; property var item; property int size: 52; spacing: 5; width: size + 30
        Rectangle { width: oc.size + 6; height: oc.size + 6; radius: (oc.size + 6) * 0.25; anchors.horizontalCenter: parent.horizontalCenter; color: "transparent"; border.width: 2
            border.color: oc.item.out ? Theme.t.separator : Theme.t.accent; opacity: oc.item.out ? 0.55 : 1
            Image { anchors.centerIn: parent; width: oc.size; height: oc.size; source: oc.item.icon || ""; sourceSize.width: 128; sourceSize.height: 128; asynchronous: true }
            Rectangle { visible: !oc.item.icon; anchors.centerIn: parent; width: oc.size; height: oc.size; radius: oc.size * 0.225; color: Theme.t.accent
                Label { anchors.centerIn: parent; text: oc.item.name.charAt(0); color: Theme.t.onAccent; font.weight: Font.Bold; font.pixelSize: oc.size * 0.42 } }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: oc.item.out ? Backend.addBack(oc.item.key === "gamemode" ? "games" : oc.item.key) : Backend.openOwn(oc.item.key) } }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: oc.item.name; font.pixelSize: 11; elide: Text.ElideRight }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: oc.item.out ? "Add back" : "Built in"; color: Theme.t.accent; font.pixelSize: 10 } }
    // An app a kit adds: ticked (or not) when it isn't here yet.
    component AddChip: Column { id: ac; property var kit; property var item; property int size: 52; property bool ticks: true; spacing: 5; width: size + 30
        readonly property bool on: win.ticked(kit, item)
        Item { width: ac.size + 6; height: ac.size + 6; anchors.horizontalCenter: parent.horizontalCenter
            Icon { anchors.centerIn: parent; item: ac.item; size: ac.size; opacity: ac.item.installed || ac.on || !ac.ticks ? 1 : 0.45 }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.show(ac.item.id) }
            Pressable { visible: ac.ticks && !ac.item.installed; x: parent.width - 14; y: -6; width: 20; height: 20; radius: 6
                color: ac.on ? Theme.t.accent : Theme.t.menu_bg; border.width: ac.on ? 0 : 1.5; border.color: Theme.t.text_secondary
                onClicked: win.tick(ac.kit, ac.item)
                Glyph { visible: ac.on; anchors.centerIn: parent; name: "check"; size: 13; ink: Theme.t.onAccent } } }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: ac.item.name; font.pixelSize: 11; elide: Text.ElideRight }
        Label { width: parent.width; horizontalAlignment: Text.AlignHCenter; font.pixelSize: 10; elide: Text.ElideRight
            text: ac.item.installed ? "Installed" : ac.item.optional ? ac.item.why : "Adds"; color: ac.item.installed ? Theme.t.accent : Theme.t.text_secondary } }
    // A picture of the app. Sample catalogues have no pictures, so they get a drawn stand-in that says so.
    component Shot: Rectangle { id: shot; property var info: ({ url: "", caption: "" }); property var item; width: 432; height: 270; radius: 12; clip: true
        color: Theme.t.group; border.width: 1; border.color: Theme.t.separator
        Item { visible: !shot.info.url; anchors.fill: parent
            Rectangle { anchors.fill: parent; radius: 12; opacity: 0.2; color: win.tone(shot.item ? shot.item.name : "") }
            Rectangle { x: 16; y: 16; width: Math.min(110, shot.width / 4); height: parent.height - 32; radius: 8; color: Theme.t.hover }
            Column { x: Math.min(142, shot.width / 4 + 32); y: 20; spacing: 12; Repeater { model: [0.8, 0.55, 0.7, 0.4]; Rectangle { required property real modelData; width: (shot.width - Math.min(170, shot.width / 4 + 60)) * modelData; height: 14; radius: 7; color: Theme.t.hover } } }
            Label { anchors { bottom: parent.bottom; right: parent.right; margins: 12 } text: "Sample image · " + (shot.info.caption || ""); secondary: true; font.pixelSize: 11 } }
        Image { id: pic; visible: !!shot.info.url; anchors.fill: parent; source: shot.info.url || ""; fillMode: Image.PreserveAspectCrop; verticalAlignment: Image.AlignTop; asynchronous: true; sourceSize.width: 900 }
        Label { visible: !!shot.info.url && pic.status !== Image.Ready; anchors.centerIn: parent; secondary: true; text: pic.status === Image.Error ? "This picture couldn't be loaded" : "Loading picture…" } }

    sidebar: [
        SideItem { objectName: "side-today"; icon: "sparkle"; text: win.narrow ? "" : "Today"; selected: win.view === "today" && !win.detail && !win.searching; onClicked: win.go("today") },
        SideItem { objectName: "side-kits"; icon: "layers"; text: win.narrow ? "" : "Kits"; selected: win.view === "kits" && !win.detail && !win.searching; onClicked: win.go("kits") },
        SideTitle { visible: !win.narrow; text: "CATEGORIES" },
        Repeater { model: Backend.categories.slice(1)
            SideItem { required property var modelData; objectName: "side-" + modelData.name; icon: modelData.icon; text: win.narrow ? "" : modelData.name
                selected: win.view === "browse" && Backend.category === modelData.name && !win.detail && !win.searching; onClicked: win.browse(modelData.name) } },
        SideTitle { visible: !win.narrow; text: "YOUR APPS" },
        SideItem { objectName: "side-installed"; icon: "download"; text: win.narrow ? "" : "Installed"; trailing: win.narrow || Backend.installedCount === 0 ? "" : String(Backend.installedCount)
            selected: win.view === "library" && win.libFilter !== "updates" && !win.detail && !win.searching; onClicked: { win.libFilter = "all"; win.go("library") } },
        SideItem { objectName: "side-updates"; icon: "refresh"; text: win.narrow ? "" : "Updates"; trailing: win.narrow || win.appUpdates.length === 0 ? "" : String(win.appUpdates.length)
            selected: win.view === "library" && win.libFilter === "updates" && !win.detail && !win.searching; onClicked: { win.libFilter = "updates"; win.go("library"); if (typeof Updates !== "undefined") Updates.look(false) } }
    ]
    islands: [
        Island { anchors { right: parent.right; rightMargin: win.liftRight } y: win.topY; IslandField { id: search; placeholder: "Search apps"; onTextChanged: { Backend.show(""); Backend.setQuery(text) } } }
    ]

    Column { visible: !Backend.available; anchors.centerIn: parent; spacing: 8; width: 400
        Glyph { name: "apps"; size: 44; ink: Theme.t.text_secondary; anchors.horizontalCenter: parent.horizontalCenter }
        Label { text: "The app catalogue isn't available"; font.pixelSize: 17; font.weight: Font.DemiBold; anchors.horizontalCenter: parent.horizontalCenter }
        Label { width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true; lineHeight: 1.3; text: "App Store installs apps with Flatpak, which isn't on this computer. On Sunna OS it is built in. Start with --demo to preview the store." } }
    Label { visible: Backend.available && !Backend.ready; anchors.centerIn: parent; text: "Reading the app catalogue…"; secondary: true }
    Column { visible: Backend.available && Backend.ready && Backend.count === 0 && Backend.installedCount === 0 && win.view !== "kits"; anchors.centerIn: parent; spacing: 8; width: 400
        Label { text: "No catalogue yet"; font.pixelSize: 17; font.weight: Font.DemiBold; anchors.horizontalCenter: parent.horizontalCenter }
        Label { width: parent.width; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; secondary: true; lineHeight: 1.3; text: "The list of apps hasn't been downloaded. Connect to the internet and try again." }
        Btn { anchors.horizontalCenter: parent.horizontalCenter; text: "Try Again"; onClicked: Backend.tryAgain() } }
    readonly property bool hasCatalogue: Backend.ready && (Backend.count > 0 || Backend.installedCount > 0)

    // ---------------- Today: the kit of the week, the App of the Week, and Flathub's own lists
    Flickable { objectName: "todayPage"; visible: win.hasCatalogue && win.view === "today" && !win.detail && !win.searching; anchors.fill: parent; contentHeight: today.height + 40; clip: true
        Column { id: today; x: 12; y: 6; width: parent.width - 36; spacing: 24
            readonly property var kit: Backend.kitOfWeek
            readonly property var pick: Backend.pick
            Column { spacing: 2
                Label { text: Qt.formatDate(new Date(), "dddd d MMMM").toUpperCase(); secondary: true; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1 }
                Label { text: "Today"; font.pixelSize: 32; font.weight: Font.Light } }
            Rectangle { objectName: "kitStory"; visible: !!today.kit.id; width: parent.width; height: 268; radius: 18; clip: true
                color: Qt.alpha(today.kit.tint || Theme.t.accent, Theme.t.dark ? 0.24 : 0.14); border.width: 1; border.color: Theme.t.separator
                Rectangle { x: parent.width - 330; y: -170; width: 520; height: 420; radius: 260; opacity: 0.16; color: today.kit.tint || Theme.t.accent }
                Eyebrow { x: 28; y: 26; text: "KIT OF THE WEEK  ·  " + (today.kit.tag || "").toUpperCase(); color: (Theme.t.dark ? today.kit.ink : today.kit.tint) || Theme.t.accent }
                Label { x: 28; y: 46; width: parent.width - 56; text: today.kit.name || ""; font.pixelSize: 30; font.weight: Font.Light; elide: Text.ElideRight }
                Label { x: 28; y: 90; width: Math.min(560, parent.width - 56); text: today.kit.line || ""; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight; lineHeight: 1.3 }
                Row { x: 22; anchors { bottom: parent.bottom; bottomMargin: 22 } spacing: 6
                    Repeater { model: today.kit.own || []; OwnChip { required property var modelData; item: modelData; size: 44 } }
                    Repeater { model: (today.kit.apps || []).filter(function (a) { return !a.optional }); AddChip { required property var modelData; kit: today.kit; item: modelData; size: 44; ticks: false } } }
                Row { anchors { right: parent.right; rightMargin: 24; bottom: parent.bottom; bottomMargin: 30 } spacing: 10
                    Btn { pill: true; height: 36; radius: 18; text: "See the Kit"; onClicked: win.go("kits") }
                    Btn { objectName: "kitStoryGet"; primary: true; height: 36; radius: 18; text: { var m = today.kit.missing || []; return m.length === 0 ? "All Here" : m.length === 1 ? "Get " + today.kit.apps.filter(function (a) { return a.id === m[0] })[0].name : "Get the Other " + m.length }
                        enabled: (today.kit.missing || []).length > 0; opacity: enabled ? 1 : 0.6; onClicked: win.kitAsk = { kit: today.kit, ids: today.kit.missing, names: today.kit.apps.filter(function (a) { return today.kit.missing.indexOf(a.id) >= 0 }).map(function (a) { return a.name }) } } } }
            Grid { width: parent.width; columns: width > 820 ? 2 : 1; columnSpacing: 18; rowSpacing: 18
                Rectangle { objectName: "pickCard"; visible: !!today.pick.id; width: parent.columns > 1 ? (parent.width - 18) / 2 : parent.width; height: 250; radius: 18; color: Theme.t.group; border.width: 1; border.color: Theme.t.separator
                    Eyebrow { x: 22; y: 20; text: "APP OF THE WEEK" }
                    Icon { x: 22; y: 46; item: today.pick; size: 64 }
                    Label { x: 100; y: 52; width: parent.width - 122; text: today.pick.name || ""; font.pixelSize: 20; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    Label { x: 100; y: 80; width: parent.width - 122; text: today.pick.summary || ""; secondary: true; elide: Text.ElideRight }
                    Label { x: 22; y: 128; width: parent.width - 44; text: today.pick.line || ""; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight; lineHeight: 1.35 }
                    Row { x: 22; anchors { bottom: parent.bottom; bottomMargin: 20 } spacing: 12
                        Get { item: today.pick; anchors.verticalCenter: parent.verticalCenter }
                        Badge { item: today.pick; anchors.verticalCenter: parent.verticalCenter } }
                    MouseArea { anchors.fill: parent; z: -1; onClicked: Backend.show(today.pick.id) } }
                Rectangle { objectName: "trendingCard"; visible: Backend.trending.length > 0; width: parent.columns > 1 ? (parent.width - 18) / 2 : parent.width; height: 250; radius: 18; color: Theme.t.group; border.width: 1; border.color: Theme.t.separator
                    Eyebrow { x: 22; y: 20; text: "TRENDING ON FLATHUB" }
                    Column { x: 22; y: 42; width: parent.width - 44
                        Repeater { model: Backend.trending.slice(0, 3); AppRow { required property var modelData; required property int index; width: parent.width; item: modelData; divider: index < 2 } } } } }
            Shelf { objectName: "shelfNew"; title: "New on Flathub"; items: Backend.newest; cap: 12 }
            Shelf { objectName: "shelfRecent"; title: "Recently updated"; items: Backend.recent; cap: 12 }
            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; lineHeight: 1.3
                text: "Trending and New are Flathub's own lists, fetched once a day. Apps come from Flathub, each in its own sandbox; where Ubuntu has an app too, its page lets you take Ubuntu's own package instead." } } }

    // ---------------- Kits: Huginn's own apps for a kind of work, and what they add
    Flickable { objectName: "kitsPage"; visible: Backend.ready && win.view === "kits" && !win.detail && !win.searching; anchors.fill: parent; contentHeight: kitsCol.height + 40; clip: true
        Column { id: kitsCol; x: 12; y: 6; width: parent.width - 36; spacing: 20
            Column { spacing: 4; width: parent.width
                Label { text: "Kits for your studio"; font.pixelSize: 32; font.weight: Font.Light }
                Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; text: "Each kit starts from Sunna's own apps, already here, and adds only what they don't do. What it adds is free and installs for everyone on this computer: untick anything you don't want." } }
            Grid { id: kitGrid; width: parent.width; columns: width > 760 ? 2 : 1; columnSpacing: 18; rowSpacing: 18
                Repeater { model: Backend.kits
                    Rectangle { id: kc; required property var modelData; objectName: "kit-" + modelData.id
                        width: kitGrid.columns > 1 ? (kitGrid.width - 18) / 2 : kitGrid.width; height: 286; radius: 18
                        color: Qt.alpha(modelData.tint || Theme.t.accent, Theme.t.dark ? 0.16 : 0.10); border.width: 1; border.color: Theme.t.separator
                        Eyebrow { x: 22; y: 20; text: (kc.modelData.tag || "").toUpperCase(); color: (Theme.t.dark ? kc.modelData.ink : kc.modelData.tint) || Theme.t.accent }
                        Label { anchors { right: parent.right; rightMargin: 22 } y: 19; text: kc.modelData.status; secondary: true; font.pixelSize: 12 }
                        Label { x: 22; y: 40; width: parent.width - 44; text: kc.modelData.name; font.pixelSize: 21; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        Label { x: 22; y: 72; width: parent.width - 44; text: kc.modelData.line; secondary: true; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
                        Flow { id: chips; x: 16; y: 120; width: parent.width - 32; spacing: 4
                            // as big as the card lets them be, all on one line
                            readonly property int n: kc.modelData.own.length + kc.modelData.apps.length
                            readonly property int size: Math.max(34, Math.min(52, Math.floor((width - (n - 1) * 4) / Math.max(1, n)) - 30))
                            Repeater { model: kc.modelData.own; OwnChip { required property var modelData; item: modelData; size: chips.size } }
                            Repeater { model: kc.modelData.apps; AddChip { required property var modelData; kit: kc.modelData; item: modelData; size: chips.size } } }
                        Label { x: 22; anchors { bottom: parent.bottom; bottomMargin: 26 } width: parent.width - 220; elide: Text.ElideRight; secondary: true; font.pixelSize: 12
                            text: { var c = win.chosen(kc.modelData); var s = c.length ? Backend.kitSize(c.map(function (a) { return a.id })) : ""; return c.length ? c.length + (c.length === 1 ? " app" : " apps") + (s ? ", " + s + " to download" : "") : "Everything in this kit is here." } }
                        Btn { objectName: "kitGet-" + kc.modelData.id; anchors { right: parent.right; rightMargin: 20; bottom: parent.bottom; bottomMargin: 20 } primary: win.chosen(kc.modelData).length > 0; height: 34; radius: 17
                            text: win.kitButton(kc.modelData); enabled: win.chosen(kc.modelData).length > 0; onClicked: win.askKit(kc.modelData) } } } }
            Label { visible: Backend.kits.length === 0; text: "The kits couldn't be read."; secondary: true } } }

    // ---------------- A category, or what a search found
    Flickable { objectName: "browsePage"; visible: win.hasCatalogue && (win.view === "browse" || win.searching) && !win.detail; anchors.fill: parent; contentHeight: browseCol.height + 40; clip: true
        Column { id: browseCol; x: 12; y: 6; width: parent.width - 36; spacing: 18
            Label { text: win.searching ? "Results for “" + search.text + "”" : Backend.category; font.pixelSize: 32; font.weight: Font.Light; width: parent.width; elide: Text.ElideRight }
            Shelf { title: ""; items: Backend.apps; visible: Backend.apps.length > 0 }
            Label { visible: Backend.apps.length === 0; text: "Nothing found."; secondary: true } } }

    // ---------------- Your apps: what's here, its updates, where each came from
    Flickable { objectName: "libraryPage"; visible: Backend.ready && win.view === "library" && !win.detail && !win.searching; anchors.fill: parent; contentHeight: lib.height + 40; clip: true
        Column { id: lib; x: 12; y: 6; width: parent.width - 36; spacing: 18
            readonly property var all: Backend.apps
            readonly property var shown: all.filter(function (a) { return win.libFilter === "updates" ? !!win.updateFor(a.id) : win.libFilter === "flathub" ? a.from === "flathub" : win.libFilter === "deb" ? a.from === "deb" : win.libFilter === "web" ? !!a.web : true })
            Column { spacing: 4
                Label { text: "Your apps"; font.pixelSize: 32; font.weight: Font.Light }
                Label { secondary: true; text: lib.all.length + (lib.all.length === 1 ? " app" : " apps") + " on this computer" + (win.appUpdates.length ? ", " + win.appUpdates.length + " with updates" : "") } }
            Rectangle { objectName: "updatesBanner"; visible: typeof Updates !== "undefined" && (win.appUpdates.length + win.runtimeUpdates.length > 0 || Updates.phase !== "idle"); width: parent.width; height: 96; radius: 18
                color: Qt.alpha(Theme.t.accent, 0.10); border.width: 1; border.color: Qt.alpha(Theme.t.accent, 0.4)
                Column { x: 22; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 200; spacing: 4
                    Label { text: typeof Updates === "undefined" ? "" : Updates.phase === "installing" ? "Updating…" : win.appUpdates.length ? (win.appUpdates.length === 1 ? "1 update is ready" : win.appUpdates.length + " updates are ready") : "Shared parts have updates"; font.pixelSize: 19; font.weight: Font.DemiBold }
                    Label { width: parent.width; elide: Text.ElideRight; secondary: true; font.pixelSize: 12
                        text: typeof Updates === "undefined" ? "" : Updates.phase === "installing" ? Updates.line : win.appUpdates.map(function (u) { return u.name }).join(", ") + (win.runtimeUpdates.length ? (win.appUpdates.length ? ", and " : "") + win.runtimeUpdates.length + (win.runtimeUpdates.length === 1 ? " shared part" : " shared parts") : "") }
                    Meter { visible: typeof Updates !== "undefined" && Updates.phase === "installing"; width: parent.width; value: typeof Updates !== "undefined" ? Updates.progress : 0 } }
                Btn { anchors { right: parent.right; rightMargin: 20; verticalCenter: parent.verticalCenter } primary: true; height: 36; radius: 18; text: "Update All"
                    visible: typeof Updates !== "undefined" && Updates.phase === "idle"; onClicked: Updates.install("app") } }
            Row { spacing: 2
                Repeater { model: [["all", "All"], ["updates", "Updates"], ["flathub", "From Flathub"], ["deb", "From Ubuntu"], ["web", "Web apps"]]
                    Btn { required property var modelData; objectName: "lib-" + modelData[0]
                        readonly property int n: lib.all.filter(function (a) { return modelData[0] === "all" ? true : modelData[0] === "updates" ? !!win.updateFor(a.id) : modelData[0] === "flathub" ? a.from === "flathub" : modelData[0] === "deb" ? a.from === "deb" : !!a.web }).length
                        visible: modelData[0] === "all" || n > 0 || win.libFilter === modelData[0]; pill: win.libFilter !== modelData[0]; primary: win.libFilter === modelData[0]; radius: 15
                        text: modelData[1] + "  " + n; onClicked: win.libFilter = modelData[0] } } }
            Flow { id: libGrid; width: parent.width; spacing: 14
                readonly property int cols: Math.max(1, Math.floor((width + 14) / 214))
                Repeater { model: lib.shown
                    Pressable { id: card; required property var modelData; readonly property var upd: win.updateFor(modelData.id)
                        width: (libGrid.width - 14 * (libGrid.cols - 1)) / libGrid.cols; height: 150; radius: 14; color: hovered ? Theme.t.hover : Theme.t.group; border.width: 1; border.color: Theme.t.separator
                        onClicked: Backend.show(modelData.id)
                        Icon { x: 16; y: 16; item: card.modelData; size: 52 }
                        Pressable { anchors { right: parent.right; rightMargin: 10; top: parent.top; topMargin: 12 } width: 30; height: 28; radius: 8; visible: Backend.busy !== card.modelData.id
                            onClicked: win.asking = card.modelData; Glyph { anchors.centerIn: parent; name: "trash"; size: 14; ink: Theme.t.text_secondary } }
                        Label { x: 16; y: 80; width: parent.width - 32; text: card.modelData.name; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        Label { x: 16; anchors { bottom: parent.bottom; bottomMargin: 20 } secondary: true; font.pixelSize: 11
                            text: card.modelData.web ? "Web app" : card.modelData.from === "deb" ? "Ubuntu" : "Flathub" }
                        Btn { anchors { right: parent.right; rightMargin: 14; bottom: parent.bottom; bottomMargin: 14 } pill: true; radius: 15
                            text: card.upd ? "Update" : "Open"; enabled: !card.upd || (typeof Updates !== "undefined" && Updates.phase === "idle")
                            onClicked: card.upd ? Updates.install(card.upd.id) : Backend.launch(card.modelData.id) } } } }
            Label { visible: lib.shown.length === 0; text: win.libFilter === "updates" ? "Your apps are up to date." : "Apps you get from the store, and web apps you install from Huginn, appear here."; secondary: true }
            // Huginn's own apps left out when it was installed: each one back with a click (its packages come from Ubuntu)
            Column { objectName: "leftOut"; visible: win.libFilter === "all" && Backend.leftOut.length > 0; width: parent.width; spacing: 10
                Label { text: "Left out when Sunna was installed"; font.pixelSize: 17; font.weight: Font.DemiBold }
                Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12
                    text: "Sunna's own apps you chose not to have. Add one back and it's in the launcher again; what it needs comes from Ubuntu (this asks for your password, and needs the internet)." }
                Flow { width: parent.width; spacing: 8
                    Repeater { model: Backend.leftOut
                        Rectangle { required property var modelData; objectName: "addBack-" + modelData.key; width: abRow.width + 28; height: 40; radius: 20
                            color: Theme.t.group; border.width: 1; border.color: Theme.t.separator
                            Row { id: abRow; anchors.centerIn: parent; spacing: 10
                                Label { text: modelData.name; anchors.verticalCenter: parent.verticalCenter; font.weight: Font.DemiBold }
                                Btn { pill: true; radius: 14; height: 28; anchors.verticalCenter: parent.verticalCenter; enabled: !modelData.busy && !Backend.leftOut.some(function (o) { return o.busy })
                                    text: modelData.busy ? "Adding…" : "Add back"; onClicked: Backend.addBack(modelData.key) } } } } } }
            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 12; lineHeight: 1.3
                text: "With automatic updates on (Settings › Software Update), apps update by themselves every few hours. Apps from Ubuntu update with the rest of the system." } } }

    // ---------------- One app
    Flickable { objectName: "appPage"; visible: win.detail; anchors.fill: parent; contentHeight: one.height + 40; clip: true
        Column { id: one; x: 12; y: 4; width: parent.width - 36; spacing: 20
            readonly property var kitsIn: win.kitsWith(win.app.id || "")
            Rectangle { objectName: "appBand"; width: parent.width; height: 214; radius: 20; clip: true
                color: Qt.alpha(win.tone(win.app.name || ""), Theme.t.dark ? 0.26 : 0.14); border.width: 1; border.color: Theme.t.separator
                Rectangle { x: parent.width - 300; y: -150; width: 460; height: 420; radius: 230; opacity: 0.3; color: win.tone(win.app.name || "") }
                Pressable { x: 14; y: 12; width: back.width + 18; height: 28; radius: 14; onClicked: Backend.show("")
                    Row { id: back; anchors.centerIn: parent; spacing: 4; Glyph { name: "back"; size: 14; ink: Theme.t.accent; anchors.verticalCenter: parent.verticalCenter }
                        Label { color: Theme.t.accent; text: win.searching ? "Results" : win.view === "today" ? "Today" : win.view === "kits" ? "Kits" : win.view === "library" ? "Your Apps" : Backend.category } } }
                Icon { x: 28; y: 58; item: win.app; size: 120 }
                Column { x: 172; y: 62; width: parent.width - 172 - (one.width > 760 ? 330 : 24); spacing: 6
                    Label { width: parent.width; text: win.app.name || ""; font.pixelSize: 30; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    Label { width: parent.width; text: win.app.summary || ""; secondary: true; font.pixelSize: 15; elide: Text.ElideRight }
                    Flow { width: parent.width; spacing: 6; topPadding: 6
                        Rectangle { visible: !!win.app.verified; height: 24; width: vt.width + 20; radius: 12; color: Qt.alpha(Theme.t.accent, 0.16)
                            Label { id: vt; anchors.centerIn: parent; text: "✓ Verified developer"; color: Theme.t.accent; font.pixelSize: 11 } }
                        Rectangle { visible: !!win.app.open && !win.app.web; height: 24; width: os.width + 20; radius: 12; color: Theme.t.hover
                            Label { id: os; anchors.centerIn: parent; text: "Open source"; font.pixelSize: 11 } }
                        Rectangle { visible: !!win.app.developer; height: 24; width: dv.width + 20; radius: 12; color: Theme.t.hover
                            Label { id: dv; anchors.centerIn: parent; text: win.app.developer || ""; font.pixelSize: 11 } }
                        Repeater { model: one.kitsIn
                            Pressable { required property var modelData; height: 24; width: kt.width + 20; radius: 12; color: hovered ? Theme.t.accent : Theme.t.hover; onClicked: win.go("kits")
                                Label { id: kt; anchors.centerIn: parent; text: "In the kit: " + modelData.name; font.pixelSize: 11 } } } } }
                Column { objectName: "getColumn"; visible: one.width > 760; anchors { right: parent.right; rightMargin: 26; verticalCenter: parent.verticalCenter; verticalCenterOffset: 12 } width: 290; spacing: 10
                    Row { spacing: 10; width: parent.width
                        Get { item: win.app; strong: true; from: win.source; width: win.app.installed && Backend.busy !== win.app.id ? 186 : 290 }
                        Btn { visible: !!win.app.installed && Backend.busy !== win.app.id; pill: true; height: 36; radius: 18; width: 94; text: "Remove"; onClicked: win.asking = win.app } }
                    Rectangle { objectName: "fromSwitch"; visible: !!win.app.deb && !win.app.web && !win.app.installed; width: parent.width; height: 32; radius: 16; color: Qt.rgba(0, 0, 0, Theme.t.dark ? 0.25 : 0.06)
                        Row { anchors { fill: parent; margins: 3 }
                            Repeater { model: [["flathub", "Flathub"], ["deb", "Ubuntu"]]
                                Pressable { required property var modelData; width: parent.width / 2; height: parent.height; radius: 13
                                    color: win.source === modelData[0] ? (Theme.t.dark ? "#ECEFF3" : "#FFFFFF") : (hovered ? Theme.t.hover : "transparent"); onClicked: win.source = modelData[0]
                                    Label { anchors.centerIn: parent; text: modelData[1]; font.pixelSize: 12; font.weight: win.source === modelData[0] ? Font.DemiBold : Font.Normal; color: win.source === modelData[0] ? "#101317" : Theme.t.text } } } } }
                    Label { visible: !!win.app.deb && !win.app.web; width: parent.width; wrapMode: Text.WordWrap; secondary: true; font.pixelSize: 11; lineHeight: 1.25; maximumLineCount: 3; elide: Text.ElideRight
                        text: (win.app.installed ? (win.app.from === "deb" ? "From Ubuntu. " : "From Flathub. ") : "")
                              + ((win.app.installed ? win.app.from === "deb" : win.source === "deb")
                                 ? (win.app.qt ? "Ubuntu's own package fits in fully: Sunna's look, and menus in the top bar. Updates with Software Update; an administrator at this computer puts it in without a password." : "Ubuntu's own package, on the system's libraries. Updates with Software Update; an administrator at this computer puts it in without a password.")
                                 : "From the developer: usually the newest, in its own sandbox. Updates come in the App Store.") } } }
            Row { visible: one.width <= 760; spacing: 10   // a narrow window: the button under the band
                Get { item: win.app; strong: true; from: win.source; width: 140 }
                Btn { visible: !!win.app.installed && Backend.busy !== win.app.id; pill: true; height: 36; radius: 18; text: "Remove"; onClicked: win.asking = win.app } }
            Card { visible: Backend.busy === win.app.id; width: parent.width; height: 44
                Label { x: 14; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 28; elide: Text.ElideRight; text: Backend.progress; font.family: Theme.t.fontMono; font.pixelSize: 12 } }
            // Facts at a glance.
            Item { id: strip; width: parent.width; height: 74
                readonly property bool fromUbuntu: win.app.installed ? win.app.from === "deb" : (!!win.app.deb && win.source === "deb")   // (the facts of the one chosen)
                readonly property var cells: [["CATEGORY", win.app.category || "", ""], ["SIZE", fromUbuntu ? (win.app.debSize || "") : (win.app.size || ""), "to download"],
                                              ["VERSION", fromUbuntu ? (win.app.debVersion || "") : (win.app.version || ""), fromUbuntu ? "Ubuntu's" : (win.app.released || "")],
                                              ["CODE", win.app.web ? "" : (win.app.open ? "Open" : "Closed"), "source"],
                                              ["RUNS IN", win.app.web ? "Huginn" : fromUbuntu ? "The system" : "A sandbox", ""]].filter(function (c) { return c[1] !== "" })
                Rectangle { width: parent.width; height: 1; color: Theme.t.separator } Rectangle { y: parent.height - 1; width: parent.width; height: 1; color: Theme.t.separator }
                Row { anchors.fill: parent
                    Repeater { model: strip.cells
                        Item { required property var modelData; required property int index; width: strip.width / strip.cells.length; height: strip.height
                            Rectangle { visible: index > 0; y: 16; width: 1; height: parent.height - 32; color: Theme.t.separator }
                            Label { y: 12; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: modelData[0]; color: Theme.t.text_secondary; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 0.5 }
                            Label { y: 28; x: 8; width: parent.width - 16; horizontalAlignment: Text.AlignHCenter; text: modelData[1]; secondary: true; font.pixelSize: 16; font.weight: Font.DemiBold; elide: Text.ElideRight }
                            Label { y: 51; width: parent.width; horizontalAlignment: Text.AlignHCenter; text: modelData[2]; color: Theme.t.text_secondary; font.pixelSize: 11 } } } } }
            // Pictures first, before you decide.
            Column { visible: !!(win.app.shots && win.app.shots.length); width: parent.width; spacing: 10
                Heading { text: "Preview" }
                Flickable { width: parent.width; height: 270; contentWidth: gallery.width; clip: true; flickableDirection: Flickable.HorizontalFlick
                    Row { id: gallery; spacing: 14; Repeater { model: win.app.shots || []; Shot { required property var modelData; info: modelData; item: win.app } } } }
                Label { visible: !!(win.app.shots && win.app.shots.length && win.app.shots[0].url); text: "Pictures are provided by the developer and load from Flathub."; color: Theme.t.text_secondary; font.pixelSize: 11 } }
            Column { width: Math.min(parent.width, 720); spacing: 6
                Label { id: desc; width: parent.width; text: win.app.description || ""; wrapMode: Text.WordWrap; lineHeight: 1.45; maximumLineCount: win.more ? 200 : 4; elide: Text.ElideRight }
                Pressable { visible: desc.truncated || win.more; width: m.width + 4; height: 22; onClicked: win.more = !win.more; Label { id: m; anchors.verticalCenter: parent.verticalCenter; text: win.more ? "less" : "more"; color: Theme.t.accent } } }
            Column { width: parent.width; spacing: 6
                Heading { text: "Information" }
                Grid { columns: one.width > 700 ? 2 : 1; columnSpacing: 36; width: parent.width
                    Repeater { model: [["Source", win.app.web ? "Huginn web app" : win.app.from === "deb" ? "Ubuntu (" + win.app.deb + ")" : win.app.from === "flathub" ? "Flathub" : (win.app.deb ? "Flathub or Ubuntu" : "Flathub")],
                                       ["Developer", win.app.developer || ""], ["Category", win.app.category || ""], ["Version", win.app.version || ""], ["Updated", win.app.released || ""],
                                       ["Download size", win.app.size || ""], ["Licence", win.app.license || ""],
                                       ["Runs in", win.app.web ? "Huginn" : win.app.from === "deb" ? "The system" : "Its own sandbox"], ["Identifier", win.app.web ? "" : (win.app.id || "")]].filter(function (r) { return r[1] !== "" })
                        Item { required property var modelData; width: (one.width - (parent.columns > 1 ? 36 : 0)) / parent.columns; height: 40
                            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.t.separator }
                            Label { anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; secondary: true }
                            Label { anchors { right: parent.right; verticalCenter: parent.verticalCenter } width: parent.width - 130; horizontalAlignment: Text.AlignRight; elide: Text.ElideMiddle; text: modelData[1] } } } } }
        } }

    // ---------------- Asking first
    Rectangle { visible: win.asking !== null || win.kitAsk !== null; anchors { fill: parent; topMargin: -60; leftMargin: -(win.sidebarWidth + 24) } radius: win.r; color: Theme.t.scrim; z: 30; MouseArea { anchors.fill: parent } }
    Rectangle { visible: win.asking !== null; z: 31; anchors.centerIn: parent; width: 400; height: 178; radius: Theme.t.radiusTile; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        Label { x: 22; y: 20; text: "Remove “" + (win.asking ? win.asking.name : "") + "”?"; font.pixelSize: 16; font.weight: Font.DemiBold }
        Label { x: 22; y: 50; width: parent.width - 44; wrapMode: Text.WordWrap; secondary: true; lineHeight: 1.3
            text: win.asking && win.asking.web ? "It leaves the launcher and dock. The website and your account there stay as they are, and you can install it again from Huginn."
                  : win.asking && win.asking.debInstalled ? "Ubuntu's package is uninstalled (removing it asks for your password). You can get it again from the store at any time."
                                               : "The app is uninstalled. You can get it again from the store at any time." }
        Row { anchors { right: parent.right; rightMargin: 22; bottom: parent.bottom; bottomMargin: 20 } spacing: 8
            Btn { text: "Cancel"; onClicked: win.asking = null } Btn { text: "Remove"; danger: true; onClicked: { Backend.remove(win.asking.id); win.asking = null } } } }
    Rectangle { objectName: "kitAsk"; visible: win.kitAsk !== null; z: 31; anchors.centerIn: parent; width: 420; height: kaCol.height + 40; radius: Theme.t.radiusTile; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.menu_border
        readonly property string size: win.kitAsk ? Backend.kitSize(win.kitAsk.ids) : ""
        Column { id: kaCol; x: 22; y: 20; width: parent.width - 44; spacing: 10
            Label { width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 16; font.weight: Font.DemiBold
                text: win.kitAsk ? "Get " + (win.kitAsk.ids.length === 1 ? win.kitAsk.names[0] : win.kitAsk.ids.length + " apps") + " for “" + win.kitAsk.kit.name + "”?" : "" }
            Label { width: parent.width; wrapMode: Text.WordWrap; secondary: true; lineHeight: 1.3
                text: win.kitAsk ? win.kitAsk.names.join(", ") + (parent.parent.size ? ": " + parent.parent.size + " to download. " : ". ") + "They go in one after the other, for everyone on this computer, and you can keep using the store (or stop one that's waiting)." : "" }
            Row { anchors.right: parent.right; spacing: 8; topPadding: 6
                Btn { text: "Cancel"; onClicked: win.kitAsk = null }
                Btn { objectName: "kitAskGet"; primary: true; text: "Get"; onClicked: { Backend.installKit(win.kitAsk.ids); win.kitAsk = null } } } } }
    Rectangle { visible: win.notice !== ""; z: 40; anchors { bottom: parent.bottom; bottomMargin: 18; horizontalCenter: parent.horizontalCenter } width: Math.min(parent.width - 40, n.implicitWidth + 32); height: 38; radius: 19; color: Theme.t.menu_bg; border.width: 1; border.color: Theme.t.danger
        Label { id: n; anchors.centerIn: parent; width: parent.width - 32; elide: Text.ElideRight; text: win.notice; color: Theme.t.danger } }
}
